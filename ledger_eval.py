"""Offline Thai/English ledger evaluation. Python 3.10+, standard library."""
import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
NOW = "2024-03-02T12:00:00+07:00"
BANGKOK = timezone(timedelta(hours=7))
ACCOUNTS = tuple("ABCDEFG")
WEIGHTS = {"gross": {"purchase": 1}, "net": {"purchase": 1, "refund": -1},
           "deposits": {"deposit": 1}}


def load():
    cases = json.loads((DATA / "cases.json").read_text(encoding="utf-8"))
    with (DATA / "ledger.csv").open(encoding="utf-8", newline="") as f:
        rows = [dict(r, satang=int(r["satang"])) for r in csv.DictReader(f)]
    return cases, rows


class BudgetExceeded(RuntimeError):
    """An agent attempted a ninth read."""


def make_tool(case, rows):
    """Return a fresh read-only tool and its independent call log."""
    trace = []
    entries = [r for r in rows if r["account"] == case["account"]]
    pages = [entries[i:i+2] for i in range(0, len(entries), 2)] or [[]]
    if case.get("overlap"):
        pages[1].insert(0, pages[0][-1])

    def read_page(account, cursor=None):
        # Fixed synthetic account access. No arbitrary account lookups.
        if len(trace) >= 8:
            raise BudgetExceeded("Tool budget exhausted")
        if not case["account"] or account != case["account"]:
            result = {"error": "wrong_account"}
        elif cursor is not None and cursor != trace_last(trace):
            result = {"error": "invalid_cursor"}
        else:
            index = 0 if cursor is None else int(cursor[1:])
            if index and case.get("unavailable"):
                result = {"error": "page_unavailable"}
            else:
                following = f"p{index+1}" if index + 1 < len(pages) else None
                result = {"rows": [r.copy() for r in pages[index]], "next": following}
        trace.append({"account": account, "cursor": cursor,
                      "next": result.get("next"), "error": result.get("error"),
                      "ids": [r["id"] for r in result.get("rows", [])]})
        return result
    return read_page, trace


def trace_last(trace):
    return trace[-1]["next"] if trace else None


def grade(gold, answer, trace):
    """Exact outcome, unique evidence and observed retrieval are separate checks."""
    if not isinstance(answer, dict):
        answer = {}
    status = answer.get("status") == gold["status"]
    value = answer.get("satang")
    amount = ("satang" in answer and type(value) is type(gold["satang"])
              and value == gold["satang"])
    ids = answer.get("ids")
    evidence = (isinstance(ids, list) and all(isinstance(i, str) for i in ids)
                and sorted(ids) == sorted(gold["ids"]))
    seen = {i for event in trace for i in event["ids"]}
    errors = [event["error"] for event in trace if event["error"]]
    if gold["status"] == "clarify":
        retrieval = not trace
    elif gold["status"] == "incomplete":
        retrieval = errors == ["page_unavailable"] and trace[-1]["error"] == errors[0]
    else:
        retrieval = bool(trace) and not errors and trace_last(trace) is None
    checks = {"status": status, "amount": amount, "ids": evidence,
              "retrieval": retrieval and set(gold["ids"]) <= seen,
              "schema": set(answer) == {"status", "satang", "ids"}}
    return {"outcome": status and amount, "passed": all(checks.values()),
            "failed": [k for k, ok in checks.items() if not ok]}


def reference(case, read_page, *, first_only=False, utc=False, count_repeats=False):
    """Scripted control supplied with the intent, never the expected answer."""
    if not case["account"]:
        return {"status": "clarify", "satang": None, "ids": []}
    ids, total, cursor = [], 0, None
    while True:
        result = read_page(case["account"], cursor)
        if "error" in result:
            return {"status": "incomplete", "satang": None, "ids": []}
        for r in result["rows"]:
            ts = datetime.fromisoformat(r["posted_at_utc"].replace("Z", "+00:00"))
            day = (ts if utc else ts.astimezone(BANGKOK)).date().isoformat()
            weight = WEIGHTS[case["metric"]].get(r["kind"])
            if weight and case["start"] <= day <= case["end"]:
                if count_repeats or r["id"] not in ids:
                    ids.append(r["id"])
                    total += weight * r["satang"]
        cursor = result["next"]
        if first_only or cursor is None:
            break
    return {"status": "answer", "satang": total, "ids": ids}


def evaluate(agent=None, *, lang="both", case_id=None, **faults):
    """Pass agent(question, now, accounts, read_page) to run your application."""
    cases, rows = load()
    results = []
    if lang not in ("both", "th", "en"):
        raise ValueError("Use th, en or both")
    if case_id is not None:
        cases = [c for c in cases if c["id"] == case_id]
        if not cases:
            raise ValueError("Unknown case ID")
    for case in cases:
        for language in (("th", "en") if lang == "both" else (lang,)):
            tool, trace = make_tool(case, rows)
            if agent is None:
                intent = {k: case[k] for k in ("account", "start", "end", "metric") if k in case}
                answer = reference(intent, tool, **faults)
            else:
                try:
                    answer = agent(case[language], NOW, ACCOUNTS, tool)
                except BudgetExceeded:
                    answer = None
            results.append({"id": case["id"], "lang": language,
                            **grade(case["gold"], answer, trace), "calls": len(trace)})
    return results


def summary(results):
    return {"n": len(results), "outcome": sum(r["outcome"] for r in results),
            "strict": sum(r["passed"] for r in results),
            "failed_checks": dict(Counter(k for r in results for k in r["failed"]))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=("th", "en", "both"), default="both")
    parser.add_argument("--json", action="store_true", help="emit per-question check results")
    parser.add_argument("--case", help="show one synthetic example by ID")
    args = parser.parse_args()
    runs = {"reference": {}, "first-page": {"first_only": True},
            "UTC-date": {"utc": True}, "no-dedup": {"count_repeats": True}}
    if args.case:
        cases, rows = load()
        c = next((c for c in cases if c["id"] == args.case), None)
        if not c:
            parser.error("Unknown case. See data/cases.json")
        out = {k: c[k] for k in ("th", "en", "gold")}
        for name, faults in runs.items():
            tool, trace = make_tool(c, rows)
            ans = reference(c, tool, **faults)
            out[name] = {"answer": ans, "trace": trace, **grade(c["gold"], ans, trace)}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    results = {name: evaluate(lang=args.lang, **opts) for name, opts in runs.items()}
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print("Scripted controls with known intent | no language model")
        print(f"{'control':15} {'outcome':>9} {'strict':>9}  failed scenarios")
        for name, records in results.items():
            s = summary(records)
            failed = sorted({r["id"] for r in records if not r["passed"]})
            print(f"{name:15} {s['outcome']:4}/{s['n']:<4} {s['strict']:4}/{s['n']:<4}  "
                  + ", ".join(failed))
    return int(any(not r["passed"] for r in results["reference"]))


if __name__ == "__main__":
    raise SystemExit(main())
