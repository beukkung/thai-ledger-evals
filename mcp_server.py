"""Expose one synthetic evaluation scenario over MCP stdio (no real bank access)."""
import argparse
import json
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import StrictInt

from ledger_eval import ACCOUNTS, NOW, BudgetExceeded, grade, load, make_tool

RULES = (
    "Only query an explicitly named account; there is no default. Otherwise clarify. "
    "Fetch every page until next is null; if a page is unavailable report incomplete. "
    "Use inclusive Bangkok dates (UTC+7); Thai years 67 and 2567 mean 2024. "
    "All amounts are integer satang. Count each transaction ID once. "
    "Gross purchases exclude refunds; net purchases subtract refunds by posting date; "
    "deposits exclude refunds. For a verified zero return 0 and []. "
    "For clarify or incomplete return null and []. Submit all contributing IDs once."
)


def build_server(task: int, lang: str, report_path: Path | None = None):
    cases, rows = load()
    if task < 1 or task > len(cases):
        raise ValueError(f"Task must be 1–{len(cases)}")
    case = cases[task - 1]
    reader, trace = make_tool(case, rows)
    completed = False
    exceeded = False
    server = FastMCP("thai-ledger-evals", instructions=(
        "Run one synthetic ledger task. Get the task, call the ledger tools as needed, "
        "and submit one final answer. Do not inspect benchmark source or expected answers."
    ))

    @server.tool(structured_output=True)
    def get_task() -> dict[str, Any]:
        """Get the user question, clock and ledger policy for this run."""
        return {"task": task, "language": lang, "question": case[lang], "now": NOW,
                "accounts": list(ACCOUNTS), "rules": RULES, "submitted": completed}

    @server.tool(structured_output=True)
    def read_page(account: str, cursor: str | None = None) -> dict[str, Any]:
        """Read synthetic transactions. Start with null cursor, then use next verbatim."""
        nonlocal exceeded
        if completed:
            return {"error": "already_submitted"}
        try:
            return reader(account, cursor)
        except BudgetExceeded:
            exceeded = True
            return {"error": "budget_exhausted"}

    @server.tool(structured_output=True)
    def submit_answer(status: Literal["answer", "clarify", "incomplete"],
                      satang: StrictInt | None, ids: list[str]) -> dict[str, Any]:
        """Submit the final structured response. This closes the run; no retry."""
        nonlocal completed
        if completed:
            return {"error": "already_submitted"}
        completed = True
        answer = {"status": status, "satang": satang, "ids": ids}
        result = grade(case["gold"], answer, trace)
        if exceeded:
            result["passed"] = False
            result["failed"].append("budget")
        report = {"task": task, "case": case["id"], "lang": lang, "answer": answer,
                  "trace": trace, **result}
        if report_path:
            # Exclusive creation prevents silent replacement of a prior evaluation.
            with report_path.open("x", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
                f.write("\n")
        return {"task": task, "lang": lang, "calls": len(trace), **result}

    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", type=int, default=1, help="Scenario number (1–15)")
    parser.add_argument("--lang", choices=("th", "en"), default="th")
    parser.add_argument("--report", type=Path, help="Write a new local JSON report at submission")
    args = parser.parse_args()
    if args.report and args.report.exists():
        parser.error("Report already exists; choose a new path")
    try:
        build_server(args.task, args.lang, args.report).run(transport="stdio")
    except ValueError as exc:
        parser.error(str(exc))
