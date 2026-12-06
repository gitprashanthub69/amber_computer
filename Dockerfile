FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AMBER_WORK=/app/workspace

WORKDIR /app

COPY requirements.txt pyproject.toml README.md ./
RUN pip install --no-cache-dir -r requirements.txt

COPY amber/ ./amber/
COPY data/ ./data/
COPY mcp_server.py specialists_mcp.py run_demo.py ./
RUN pip install --no-cache-dir --no-deps -e .

EXPOSE 8765

CMD ["python", "-m", "amber", "demo"]
