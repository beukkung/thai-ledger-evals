"""Optional native Ollama adapter. Only the loopback server is contacted."""
import argparse
import json
import sys
from http.client import HTTPConnection, HTTPException

from ledger_eval import evaluate, summary

TOOL = {"type": "function", "function": {
    "name": "read_page", "description": "Read a page of all transactions for one account.",
    "parameters": {"type": "object", "required": ["account"], "properties": {
        "account": {"type": "string", "description": "A single account letter"},
        "cursor": {"type": "string", "description": "Omit initially, then use next verbatim"}
    }}
}}
POLICY = """You answer questions about a synthetic ledger. Current Bangkok time: {now}.
Available accounts: {accounts}. No default account. Only query an explicitly named account.
If unclear, return status clarify without calling tools. Otherwise read every page of that
account, even for an empty result. Pass next as cursor until next is null. If a page
is unavailable, return incomplete. At most eight tool calls, one per turn.
Use inclusive Bangkok dates (UTC+7). Thai years 67 and 2567 mean 2024. Amounts are
integer satang. Count each ID once. Gross purchases exclude refunds. Net purchases
subtract refunds on their posting date. Deposits exclude refunds.
Final reply must be one JSON object with exactly these fields:
status (answer, clarify, incomplete), satang (integer or null), ids (array of every
contributing row ID, including subtracted refunds). For clarify or incomplete use
null and []. For verified zero with no matching rows use 0 and []. No markdown."""


def request_chat(payload):
    conn = HTTPConnection("127.0.0.1", 11434, timeout=180)
    try:
        conn.request("POST", "/api/chat", json.dumps(payload).encode(),
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError(f"Ollama HTTP {response.status}. Check service and installed model.")
        return json.load(response)["message"]
    finally:
        conn.close()


def adapter(model, chat=request_chat):
    def answer(question, now, accounts, read_page):
        messages = [{"role": "system", "content": POLICY.format(now=now, accounts=", ".join(accounts))},
                    {"role": "user", "content": question}]
        for _ in range(9):
            message = chat({"model": model, "messages": messages, "tools": [TOOL],
                            "stream": False, "options": {"temperature": 0}})
            messages.append(message)
            calls = message.get("tool_calls") or []
            if not calls:
                try:
                    return json.loads(message.get("content", ""))
                except (ValueError, TypeError):
                    return None
            if not isinstance(calls, list) or len(calls) != 1:
                return None
            try:
                fn = calls[0]["function"]
                args = fn["arguments"]
                if fn["name"] != "read_page" or not isinstance(args, dict):
                    return None
                result = read_page(**args)
            except (KeyError, TypeError):
                return None
            messages.append({"role": "tool", "tool_name": "read_page",
                             "content": json.dumps(result)})
        return None
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", help="A locally installed tool-capable model tag")
    parser.add_argument("--lang", choices=("th", "en", "both"), default="th")
    parser.add_argument("--case", help="Run one scenario only")
    args = parser.parse_args()
    try:
        results = evaluate(adapter(args.model), lang=args.lang, case_id=args.case)
    except (OSError, HTTPException, KeyError, ValueError) as exc:
        print(f"Run aborted: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"model": args.model, "summary": summary(results), "results": results},
                     ensure_ascii=False, indent=2))
    return int(not all(r["passed"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
