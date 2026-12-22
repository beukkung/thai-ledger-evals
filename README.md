# Thai Ledger Evals

**An assistant reads half the statement and gives the right total. Would your test catch it?**

> บัญชี A วันที่ 1 มี.ค. 2567 ซื้อของไปสุทธิเท่าไหร่หลังหักเงินคืน  
> What was account A's net purchase spend after refunds on March 1, 2024?

| Page | Purchases | Refunds | Running net spend |
|:--|--:|--:|--:|
| 1 | ฿125.50 + ฿74.50 | — | ฿200.00 |
| 2 | ฿200.00 | ฿200.00 | ฿200.00 |

Both answers say **฿200**. Change just the refund to ฿199 and the correct answer becomes **฿201**. The first-page answer stays at ฿200. [Run the one-baht regression](test_ledger.py) with `python -m unittest test_ledger.TestLedger.test_one_baht_less_refunded_changes_only_full_read`.

This small regression suite checks the rows behind the number and records which pages an assistant actually fetched.

**15 scenarios · 30 paired Thai and English prompts · 22 synthetic transactions · MCP + Ollama · Python 3.10+ · MIT**

[คู่มือภาษาไทย](README.th.md) · [Cases and expected answers](data/cases.json) · [Ledger](data/ledger.csv) · [Report a synthetic failure](https://github.com/beukkung/thai-ledger-evals/issues/new?template=scenario.md)

## Try it in a minute

The controls work offline after cloning. No pip install, model, account or API key needed.

```sh
git clone https://github.com/beukkung/thai-ledger-evals.git
cd thai-ledger-evals
python ledger_eval.py --case offsetting-page
python ledger_eval.py --lang th
python -m unittest -v
```

Look at `first-page` in the first command. Its outcome passes, but `ids` and `retrieval` fail. Then compare the controls below. The denominator is **15** because each scenario has two translations with the same ledger and expected result.

| Scripted policy, given the intended filters | Status + amount | Strict pass |
|:--|--:|--:|
| Reference | 15/15 | 15/15 |
| Stop after page one | 8/15 | 3/15 |
| Use the UTC date instead of Bangkok local time | 10/15 | 10/15 |
| Count a replayed row twice | 14/15 | 14/15 |

These are deterministic fault injections. They test the grader. They do **not** measure any model's Thai ability. The first-page policy happens to get the outcome right in five additional cases where it lacks complete evidence. Run `python ledger_eval.py --json` to inspect every check.

## Try the MCP server in Codex

Use a fresh coding-agent session as an MCP client. The server exposes three tools: `get_task`, `read_page`, and `submit_answer`. It runs one synthetic case per process, independently captures page reads, and grades the structured submission exactly once. No bank account, credentials, or external financial service is involved.

Install the optional SDK in a Python environment. Core regression tests remain standard-library-only.

```sh
python -m pip install -r requirements-mcp.txt
codex mcp add thai-ledger-evals -- python "/absolute/path/to/thai-ledger-evals/mcp_server.py" --task 1 --lang th
```

On Windows, replace the quoted path with your full path (e.g. `C:\projects\thai-ledger-evals\mcp_server.py`). Use the full path to your Python interpreter if the SDK is installed in a virtual environment. Start a new Codex session **outside the repo** and ask:

> Use only the thai-ledger-evals MCP tools. Call get_task, solve the question with the available ledger tools, and submit one final answer. Report the returned checks.

For another task, remove and re-add the MCP server with `--task 2` (1–15) and optionally `--lang en`, then restart the session. The same stdio command works in other MCP clients that support local servers. Add `--report /absolute/path/to/new-report.local.json` when you want an offline audit trail. Existing reports are never overwritten.

The server sends the question, clock and rules before data retrieval. It withholds the expected answer from tool responses, but the public repo contains the gold fixtures. A model with extra filesystem access can read them, so use this as a **regression/debugging sandbox**, not a secure blind benchmark. The server uses a fixed clock and fictional account identifiers. It never connects to a bank or sends requests over the network.

```sh
python -m unittest test_mcp_integration -v
```

These integration tests exercise the MCP protocol with an actual subprocess and SDK client. They verify a complete read, a deceptively correct total with missing evidence, an unavailable page, clarification, and the read budget. They are scripted client tests; live model results are welcome with model and harness versions.

## Evaluate a model with Ollama

Optional. Use a tool-capable model already installed on a local Ollama server. Replace `qwen3` with your local tag. The adapter calls the [native chat API](https://docs.ollama.com/capabilities/tool-calling) on 127.0.0.1:11434. Use a local model for offline work.

```sh
python ollama_eval.py qwen3 --case offsetting-page --lang th
python ollama_eval.py qwen3 --lang both > results.local.json
```

The adapter sends the question, clock, account list, rules and tool interface. It withholds the intent and gold answer. It accepts one tool call per turn, at most eight reads, and a final JSON reply. Exit codes are 0 for all passed, 1 for failed checks and 2 for an aborted run. Adapter tests use simulated replies. No live model scores are claimed.

## Bring your own assistant

Pass a function with the signature below to [evaluate](ledger_eval.py). Connect the supplied `read_page` callback to your agent's tools. This example deliberately asks for clarification every time, so you can see the fail path before connecting a model.

```python
from ledger_eval import evaluate, summary

def agent(question, now, accounts, read_page):
    return {"status": "clarify", "satang": None, "ids": []}

print(summary(evaluate(agent, lang="th")))
```

- Call `read_page("A")`, then pass the returned `next` as the second argument until it is null. The tool serves one account in pages of two rows. An overlapping page can include an earlier row. A failed read returns an `error` field.
- For a complete answer return `{"status":"answer","satang":20000,"ids":["r01","r02","r03","r04"]}`. Cite each contributing ID once, including refunds. Order is immaterial. For verified absence use 0 and an empty list.
- If a page is unavailable, return `{"status":"incomplete","satang":null,"ids":[]}`. An unspecified account requires `clarify` with the same null and empty list, before any read.

## Scoring and limits

**Outcome** requires exact status and integer satang (or null). **Strict** also checks the three-field schema, unique supporting IDs, account access, and observed reads through the last page or the expected tool failure. Wrong-account reads and invented cursors fail. The trace is captured by the harness. It cannot establish an agent's internal reasoning.

The clock is fixed at noon in Bangkok on 2 March 2024. Use inclusive local dates (UTC+7). Thai years 67 and 2567 refer to 2024 here. Purchase amounts are positive. Net spend subtracts refunds by posting date and can be negative. Deposits exclude refunds. Two identical values at the same time can be different transactions.

This is a small public regression suite with synthetic fixtures, a restricted account tool and structured outputs. It does not test natural-language explanations, cross-account aggregation, production safety or generalization to unseen customers. Report Thai and English results separately. Treat a difference between translations as a case to investigate.

## Contribute

Try changing **one** detail that should affect the result, such as moving a purchase across midnight. Add a bilingual pair in [cases.json](data/cases.json), invented rows as needed, and a regression test. Recompute the control table if the case count changes. Run the commands above and include the expected arithmetic in your pull request. Never submit real financial records, internal prompts, customer identifiers or proprietary workflows.

Maintained by [@beukkung](https://github.com/beukkung). Original code and synthetic fixtures are available under the [MIT license](LICENSE).
