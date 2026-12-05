"""End-to-end demo: crash + restart, approvals, multi-day events, tool outage, unseen job, and specialist conflict detection.
Usage: python run_demo.py [--planner offline|llm|auto] [--data-dir PATH] [--messy]"""
from amber.demo import human, main, run_demo, show

__all__ = ["human", "show", "run_demo", "main"]


if __name__ == "__main__":
    main(default_planner="auto")
