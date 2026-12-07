"""SQLite state: jobs, persistent multi-day plan steps, append-only action log, and simulated clock.
Everything the agent needs to resume after a restart lives here."""
import contextlib, sqlite3, json, hashlib, logging, os, uuid, datetime as dt
from . import config

logger = logging.getLogger(__name__)

PLAN_STATUSES = ("pending", "in_progress", "done", "waiting_approval", "blocked")
GENESIS_HASH = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, goal TEXT, status TEXT,
  report TEXT, planner TEXT, created_day INT);
CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INT, tool TEXT,
  args TEXT, idem TEXT, status TEXT, result TEXT, reason TEXT, sources TEXT,
  approved INT DEFAULT 0, approved_by TEXT, comment TEXT, notes TEXT DEFAULT '', sim_day INT, ts TEXT,
  prev_hash TEXT DEFAULT '', hash TEXT DEFAULT '',
  UNIQUE(job_id, idem));
CREATE TABLE IF NOT EXISTS plan_steps(id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INT, step_key TEXT,
  title TEXT, status TEXT, notes TEXT DEFAULT '', updated_day INT,
  UNIQUE(job_id, step_key));
CREATE TABLE IF NOT EXISTS outbox(action_id INT PRIMARY KEY, job_id INT NOT NULL, idem TEXT NOT NULL UNIQUE,
  recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
  submittal_id TEXT DEFAULT '', chase_round INT DEFAULT 1, sim_day INT NOT NULL,
  approved_by TEXT DEFAULT '', eml_file TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', created_ts TEXT NOT NULL, exported_ts TEXT);
"""


def _canonical_action_payload(row: dict, prev_hash: str) -> str:
    payload = {
        "id": int(row["id"]),
        "job_id": int(row["job_id"]),
        "tool": row["tool"] or "",
        "args": row["args"] or "",
        "idem": row["idem"] or "",
        "status": row["status"] or "",
        "result": row["result"] or "",
        "reason": row["reason"] or "",
        "sources": row["sources"] or "",
        "approved": int(row["approved"] or 0),
        "approved_by": row["approved_by"] or "",
        "comment": row["comment"] or "",
        "notes": row["notes"] or "",
        "sim_day": int(row["sim_day"] if row["sim_day"] is not None else 0),
        "ts": row["ts"] or "",
        "prev_hash": prev_hash or "",
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _compute_action_hash(row: dict, prev_hash: str) -> str:
    return hashlib.sha256(_canonical_action_payload(row, prev_hash).encode("utf-8")).hexdigest()


def _rechain_from(c: sqlite3.Connection, start_aid: int) -> None:
    """Recompute SHA-256 hash chain from start_aid forward inside the current SQLite transaction."""
    prev_row = c.execute("SELECT hash FROM actions WHERE id < ? ORDER BY id DESC LIMIT 1", (int(start_aid),)).fetchone()
    prev = (prev_row["hash"] if prev_row else GENESIS_HASH) or GENESIS_HASH
    rows = c.execute("SELECT * FROM actions WHERE id >= ? ORDER BY id ASC", (int(start_aid),)).fetchall()
    updates = []
    for r in rows:
        rd = dict(r)
        h = _compute_action_hash(rd, prev)
        updates.append((prev, h, rd["id"]))
        prev = h
    if updates:
        c.executemany("UPDATE actions SET prev_hash=?, hash=? WHERE id=?", updates)
    last_row = c.execute("SELECT hash FROM actions ORDER BY id DESC LIMIT 1").fetchone()
    head = (last_row["hash"] if last_row else GENESIS_HASH) or GENESIS_HASH
    total = int(c.execute("SELECT COUNT(*) FROM actions").fetchone()[0])
    c.execute("INSERT OR REPLACE INTO meta VALUES('audit_chain_head', ?)", (head,))
    c.execute("INSERT OR REPLACE INTO meta VALUES('audit_chain_count', ?)", (str(total),))


@contextlib.contextmanager
def conn():
    """Open SQLite connection to the workspace state database and close it deterministically on exit."""
    os.makedirs(config.work(), exist_ok=True)
    c = sqlite3.connect(config.db_path())
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA synchronous=NORMAL")
    try:
        yield c
        c.commit()
    except Exception:
        logger.exception("SQLite transaction failed; rolling back")
        c.rollback()
        raise
    finally:
        c.close()


def init():
    """Initialize SQLite tables, default simulated day=0 metadata, and migrate audit hash columns if needed."""
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(actions)").fetchall()}
        if "prev_hash" not in cols:
            c.execute("ALTER TABLE actions ADD COLUMN prev_hash TEXT DEFAULT ''")
        if "hash" not in cols:
            c.execute("ALTER TABLE actions ADD COLUMN hash TEXT DEFAULT ''")
        has_head = c.execute("SELECT 1 FROM meta WHERE k='audit_chain_head'").fetchone() is not None
        if not has_head:
            rows = c.execute("SELECT id, hash FROM actions ORDER BY id ASC").fetchall()
            if not rows:
                c.execute("INSERT OR IGNORE INTO meta VALUES('audit_chain_head', ?)", (GENESIS_HASH,))
                c.execute("INSERT OR IGNORE INTO meta VALUES('audit_chain_count', '0')")
            elif all(not (r["hash"] or "") for r in rows):
                _rechain_from(c, int(rows[0]["id"]))
        c.execute("INSERT OR IGNORE INTO meta VALUES('day','0')")


def get_meta(k: str, default=None):
    """Fetch a metadata string value by key."""
    with conn() as c:
        r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default


def set_meta(k: str, v):
    """Persist a metadata key/value pair."""
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))


def day() -> int:
    """Return current simulated day offset."""
    return int(get_meta("day", "0"))


def set_day(d: int):
    """Persist current simulated day offset."""
    set_meta("day", d)


def _dec(r):
    if r is None:
        return None
    d = dict(r)
    for k in ("args", "result", "sources", "report"):
        if k in d and d[k]:
            d[k] = json.loads(d[k])
    return d


def create_job(goal: str, planner: str) -> int:
    """Create a new job record and return its integer ID."""
    with conn() as c:
        cur = c.execute("INSERT INTO jobs(goal,status,planner,created_day) VALUES(?,?,?,?)",
                        (goal, "created", planner, day()))
        return cur.lastrowid


def get_job(job_id: int):
    """Return decoded job row dict, or None if not found."""
    with conn() as c:
        return _dec(c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


def list_jobs() -> list[dict]:
    """Return all job rows ordered by ID."""
    with conn() as c:
        return [_dec(r) for r in c.execute("SELECT * FROM jobs ORDER BY id")]


def update_job(job_id: int, **kw):
    """Update columns on a job row (JSON-encoding report payloads)."""
    if "report" in kw:
        kw["report"] = json.dumps(kw["report"])
    sets = ",".join(f"{k}=?" for k in kw)
    with conn() as c:
        c.execute(f"UPDATE jobs SET {sets} WHERE id=?", (*kw.values(), job_id))


def upsert_plan_step(job_id: int, step_key: str, title: str, status: str, notes: str = "") -> dict:
    """Insert or update a persisted plan step for a job."""
    if status not in PLAN_STATUSES:
        raise ValueError(f"invalid plan status {status!r}; expected one of {PLAN_STATUSES}")
    with conn() as c:
        c.execute(
            """INSERT INTO plan_steps(job_id,step_key,title,status,notes,updated_day)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(job_id,step_key) DO UPDATE SET
                 title=excluded.title, status=excluded.status,
                 notes=excluded.notes, updated_day=excluded.updated_day""",
            (job_id, step_key, title, status, notes, day()),
        )
        r = c.execute("SELECT * FROM plan_steps WHERE job_id=? AND step_key=?", (job_id, step_key)).fetchone()
        return dict(r)


def get_plan(job_id: int) -> list[dict]:
    """Return persisted plan steps for a job ordered by creation."""
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT step_key,title,status,notes,updated_day FROM plan_steps WHERE job_id=? ORDER BY id", (job_id,))]


def idem_key(tool: str, args: dict, nonce: str = "") -> str:
    """Compute stable deterministic hash key for side-effect deduplication."""
    return hashlib.sha1((tool + json.dumps(args, sort_keys=True) + nonce).encode()).hexdigest()[:16]


def new_action(job_id, tool, args, reason, key_args=None):
    """Returns (action, existed). Side-effecting tools pass key_args (their stable identity) and are de-duplicated on it;
    read-only tools pass None and every call is logged."""
    idem = idem_key(tool, key_args) if key_args is not None else idem_key(tool, args, uuid.uuid4().hex)
    with conn() as c:
        r = c.execute("SELECT * FROM actions WHERE job_id=? AND idem=?", (job_id, idem)).fetchone()
        if r:
            return _dec(r), True
        cur = c.execute("INSERT INTO actions(job_id,tool,args,idem,status,reason,sim_day,ts) VALUES(?,?,?,?,?,?,?,?)",
                        (job_id, tool, json.dumps(args), idem, "planned", reason, day(),
                         dt.datetime.now().isoformat(timespec="seconds")))
        _rechain_from(c, cur.lastrowid)
        return _dec(c.execute("SELECT * FROM actions WHERE id=?", (cur.lastrowid,)).fetchone()), False


def get_action(aid: int):
    """Fetch a decoded action row by action ID."""
    with conn() as c:
        return _dec(c.execute("SELECT * FROM actions WHERE id=?", (aid,)).fetchone())


def update_action(aid: int, **kw):
    """Update fields on an action row."""
    allowed = {"status", "result", "sources", "approved", "approved_by", "comment", "notes", "reason", "sim_day"}
    bad = set(kw) - allowed
    if bad:
        raise ValueError(f"unsupported action update columns: {sorted(bad)}")
    for k in ("result", "sources"):
        if k in kw:
            kw[k] = json.dumps(kw[k])
    sets = ",".join(f"{k}=?" for k in kw)
    with conn() as c:
        c.execute(f"UPDATE actions SET {sets} WHERE id=?", (*kw.values(), aid))
        _rechain_from(c, aid)


def list_actions(job_id: int) -> list[dict]:
    """Return all actions for a job ordered by action ID."""
    with conn() as c:
        return [_dec(r) for r in c.execute("SELECT * FROM actions WHERE job_id=? ORDER BY id", (job_id,))]


def pending(job_id: int | None = None) -> list[dict]:
    """Return pending_approval actions globally or for a specific job."""
    q, a = "SELECT * FROM actions WHERE status='pending_approval'", ()
    if job_id is not None:
        q, a = q + " AND job_id=?", (job_id,)
    with conn() as c:
        return [_dec(r) for r in c.execute(q + " ORDER BY id", a)]


def add_note(aid: int, text: str):
    """Append a note entry onto an action row."""
    with conn() as c:
        c.execute("UPDATE actions SET notes = notes || ? WHERE id=?", (text + "; ", aid))
        _rechain_from(c, aid)


def deterministic_eml_filename(action_id: int, subject: str, submittal_id: str = "", chase_round: int = 1) -> str:
    """Compute immutable outbox relative path keyed strictly by SQLite action_id."""
    import re
    raw_tag = str(submittal_id or "").strip() or re.sub(r"[^A-Za-z0-9]+", "_", str(subject or "")).strip("_")[:28] or "msg"
    safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_tag).strip("_") or "msg"
    return f"outbox/act_{int(action_id):04d}_{safe_tag}_r{int(chase_round or 1)}.eml"


def approve_action_and_enqueue_outbox(aid: int, who: str, comment: str) -> dict | None:
    """Atomically approve an irreversible action and persist its durable outbox row in SQLite."""
    now_ts = dt.datetime.now().isoformat(timespec="seconds")
    with conn() as c:
        row = c.execute("SELECT * FROM actions WHERE id=?", (aid,)).fetchone()
        if not row:
            return None
        act = _dec(row)
        if act["status"] != "pending_approval":
            return None
        c.execute(
            "UPDATE actions SET status='approved', approved=1, approved_by=?, comment=? WHERE id=?",
            (who, comment, aid),
        )
        _rechain_from(c, aid)
        if act["tool"] == "send_email":
            args = act.get("args") or {}
            sid = str(args.get("submittal_id") or "")
            rnd = int(args.get("round") or 1)
            subj = str(args.get("subject") or "")
            eml_rel = deterministic_eml_filename(aid, subj, submittal_id=sid, chase_round=rnd)
            c.execute(
                """INSERT OR IGNORE INTO outbox
                   (action_id, job_id, idem, recipient, subject, body, submittal_id, chase_round, sim_day, approved_by, eml_file, status, created_ts)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,'queued',?)""",
                (
                    aid,
                    act["job_id"],
                    act["idem"],
                    str(args.get("to") or ""),
                    subj,
                    str(args.get("body") or ""),
                    sid,
                    rnd,
                    int(act.get("sim_day") if act.get("sim_day") is not None else day()),
                    who,
                    eml_rel,
                    now_ts,
                ),
            )
        return _dec(c.execute("SELECT * FROM actions WHERE id=?", (aid,)).fetchone())


def ensure_outbox_entry(act: dict) -> dict:
    """Ensure a durable SQLite outbox row exists for an approved send_email action."""
    aid = int(act["id"])
    args = act.get("args") or {}
    sid = str(args.get("submittal_id") or "")
    rnd = int(args.get("round") or 1)
    subj = str(args.get("subject") or "")
    eml_rel = deterministic_eml_filename(aid, subj, submittal_id=sid, chase_round=rnd)
    now_ts = dt.datetime.now().isoformat(timespec="seconds")
    with conn() as c:
        c.execute(
            """INSERT OR IGNORE INTO outbox
               (action_id, job_id, idem, recipient, subject, body, submittal_id, chase_round, sim_day, approved_by, eml_file, status, created_ts)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,'queued',?)""",
            (
                aid,
                int(act["job_id"]),
                str(act["idem"]),
                str(args.get("to") or ""),
                subj,
                str(args.get("body") or ""),
                sid,
                rnd,
                int(act.get("sim_day") if act.get("sim_day") is not None else day()),
                str(act.get("approved_by") or ""),
                eml_rel,
                now_ts,
            ),
        )
        row = c.execute("SELECT * FROM outbox WHERE action_id=?", (aid,)).fetchone()
        return dict(row)


def get_outbox_entry(aid: int) -> dict | None:
    """Return durable SQLite outbox record for an action_id, if any."""
    with conn() as c:
        row = c.execute("SELECT * FROM outbox WHERE action_id=?", (aid,)).fetchone()
    return dict(row) if row else None


def mark_outbox_delivered_and_action_done(aid: int, result_data: dict, sources: list) -> None:
    """Atomically commit outbox='exported' and actions='done' inside one SQLite transaction."""
    now_ts = dt.datetime.now().isoformat(timespec="seconds")
    with conn() as c:
        c.execute(
            "UPDATE outbox SET status='exported', exported_ts=? WHERE action_id=?",
            (now_ts, aid),
        )
        c.execute(
            "UPDATE actions SET status='done', result=?, sources=? WHERE id=?",
            (json.dumps(result_data), json.dumps(sources), aid),
        )
        _rechain_from(c, aid)


def verify_action_chain(job_id: int | None = None, work_dir: str | None = None) -> dict:
    """Verify the SHA-256 hash chain over SQLite actions (detecting modified, missing, or truncated rows)."""
    dbp = os.path.join(work_dir, "amber_state.db") if work_dir else config.db_path()
    if not os.path.exists(dbp):
        return {
            "ok": True,
            "checked_rows": 0,
            "job_rows": 0,
            "broken_action_id": None,
            "broken_job_id": None,
            "error": "",
            "head_hash": GENESIS_HASH,
            "status_label": "Audit chain: intact (0 rows)",
        }
    c = sqlite3.connect(dbp)
    c.row_factory = sqlite3.Row
    try:
        has_actions = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='actions'").fetchone()
        if not has_actions:
            return {
                "ok": True,
                "checked_rows": 0,
                "job_rows": 0,
                "broken_action_id": None,
                "broken_job_id": None,
                "error": "",
                "head_hash": GENESIS_HASH,
                "status_label": "Audit chain: intact (0 rows)",
            }
        rows = c.execute("SELECT * FROM actions ORDER BY id ASC").fetchall()
        m_head = c.execute("SELECT v FROM meta WHERE k='audit_chain_head'").fetchone()
        m_cnt = c.execute("SELECT v FROM meta WHERE k='audit_chain_count'").fetchone()
        meta_head = m_head["v"] if m_head else None
        meta_cnt = int(m_cnt["v"]) if m_cnt else None
    finally:
        c.close()

    job_rows = sum(1 for r in rows if job_id is None or int(r["job_id"]) == int(job_id))
    if not rows:
        if meta_cnt is not None and meta_cnt > 0:
            err = f"expected {meta_cnt} action row(s) per meta, found 0 (deleted rows)"
            return {
                "ok": False,
                "checked_rows": 0,
                "job_rows": 0,
                "broken_action_id": None,
                "broken_job_id": None,
                "error": err,
                "head_hash": GENESIS_HASH,
                "status_label": f"Audit chain: BROKEN ({err})",
            }
        return {
            "ok": True,
            "checked_rows": 0,
            "job_rows": 0,
            "broken_action_id": None,
            "broken_job_id": None,
            "error": "",
            "head_hash": GENESIS_HASH,
            "status_label": "Audit chain: intact (0 rows)",
        }

    expected_prev = GENESIS_HASH
    checked = 0
    for idx, r in enumerate(rows):
        rd = dict(r)
        aid = int(rd["id"])
        jid = int(rd["job_id"])
        stored_prev = rd.get("prev_hash") or ""
        stored_hash = rd.get("hash") or ""
        if stored_prev != expected_prev:
            err = (
                f"prev_hash mismatch at action #{aid} (possible deleted or reordered row)"
                if idx > 0 else f"prev_hash mismatch at first action #{aid} (initial row may have been deleted)"
            )
            return {
                "ok": False,
                "checked_rows": checked,
                "job_rows": job_rows,
                "broken_action_id": aid,
                "broken_job_id": jid,
                "error": err,
                "head_hash": expected_prev,
                "status_label": f"Audit chain: BROKEN at action #{aid} ({err})",
            }
        exp_hash = _compute_action_hash(rd, stored_prev)
        if not stored_hash or stored_hash != exp_hash:
            err = f"hash mismatch at action #{aid} (row contents altered)"
            return {
                "ok": False,
                "checked_rows": checked,
                "job_rows": job_rows,
                "broken_action_id": aid,
                "broken_job_id": jid,
                "error": err,
                "head_hash": expected_prev,
                "status_label": f"Audit chain: BROKEN at action #{aid} ({err})",
            }
        expected_prev = exp_hash
        checked += 1

    if meta_cnt is not None and meta_cnt != len(rows):
        last_aid = int(rows[-1]["id"])
        err = f"action count mismatch ({len(rows)} vs expected {meta_cnt}; row deletion suspected)"
        return {
            "ok": False,
            "checked_rows": checked,
            "job_rows": job_rows,
            "broken_action_id": last_aid,
            "broken_job_id": int(rows[-1]["job_id"]),
            "error": err,
            "head_hash": expected_prev,
            "status_label": f"Audit chain: BROKEN ({err})",
        }
    if meta_head and meta_head != expected_prev:
        last_aid = int(rows[-1]["id"])
        err = f"chain head mismatch at action #{last_aid}"
        return {
            "ok": False,
            "checked_rows": checked,
            "job_rows": job_rows,
            "broken_action_id": last_aid,
            "broken_job_id": int(rows[-1]["job_id"]),
            "error": err,
            "head_hash": expected_prev,
            "status_label": f"Audit chain: BROKEN at action #{last_aid} ({err})",
        }

    return {
        "ok": True,
        "checked_rows": checked,
        "job_rows": job_rows,
        "broken_action_id": None,
        "broken_job_id": None,
        "error": "",
        "head_hash": expected_prev,
        "status_label": f"Audit chain: intact ({checked} rows)",
    }


def list_outbox(job_id: int | None = None) -> list[dict]:
    """Return persisted outbox rows globally or filtered by job_id."""
    q, a = "SELECT * FROM outbox", ()
    if job_id is not None:
        q, a = q + " WHERE job_id=?", (job_id,)
    with conn() as c:
        return [dict(r) for r in c.execute(q + " ORDER BY action_id", a)]
