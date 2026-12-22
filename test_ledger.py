import json
import unittest
from datetime import datetime

from ledger_eval import evaluate, grade, load, make_tool, reference, summary, NOW
from ollama_eval import adapter


def call(account, cursor=None):
    args = {"account": account}
    if cursor:
        args["cursor"] = cursor
    return {"role": "assistant", "tool_calls": [
        {"function": {"name": "read_page", "arguments": args}}]}


class TestLedger(unittest.TestCase):
    def setUp(self):
        cases, self.rows = load()
        self.by_id = {c["id"]: c for c in cases}
        self.assertEqual(len(self.by_id), len(cases))
        self.a = self.by_id["offsetting-page"]

    def test_data_integrity(self):
        ids = {r["id"] for r in self.rows}
        self.assertEqual(len(ids), len(self.rows))
        for row in self.rows:
            self.assertGreater(row["satang"], 0)
            self.assertLess(datetime.fromisoformat(row["posted_at_utc"].replace("Z", "+00:00")),
                            datetime.fromisoformat(NOW))
        for c in self.by_id.values():
            self.assertTrue(c["th"] and c["en"])
            self.assertLessEqual(set(c["gold"]["ids"]), ids)

    def test_reference(self):
        results = evaluate()
        self.assertEqual(len(results), 2 * len(self.by_id))
        self.assertTrue(all(r["passed"] for r in results))

    def test_first_page_can_look_correct(self):
        results = evaluate(first_only=True, lang="th")
        trap = next(r for r in results if r["id"] == self.a["id"])
        self.assertTrue(trap["outcome"])
        self.assertEqual(trap["failed"], ["ids", "retrieval"])
        self.assertEqual(summary(results)["strict"], 3)
        self.assertEqual(summary(results)["outcome"], 8)

    def test_one_baht_less_refunded_changes_only_full_read(self):
        rows = [dict(r, satang=19900) if r["id"] == "r04" else r for r in self.rows]
        for first_only, expected in ((False, 20100), (True, 20000)):
            tool, _ = make_tool(self.a, rows)
            answer = reference(self.a, tool, first_only=first_only)
            self.assertEqual(answer["satang"], expected)

    def test_utc_fault(self):
        self.assertEqual({r["id"] for r in evaluate(utc=True) if not r["passed"]},
                         {"leap-day", "midnight", "previous-month", "previous-year", "new-year"})

    def test_replayed_row(self):
        self.assertEqual({r["id"] for r in evaluate(count_repeats=True) if not r["passed"]},
                         {"overlap"})

    def test_correct_guess_without_reads(self):
        gold = self.a["gold"]
        self.assertEqual(grade(gold, gold, [])["failed"], ["retrieval"])

    def test_schema_and_ids(self):
        tool, trace = make_tool(self.a, self.rows)
        tool("A", tool("A")["next"])
        gold = self.a["gold"]
        self.assertTrue(grade(gold, dict(gold, ids=gold["ids"][::-1]), trace)["passed"])
        for patch in ({"satang": 20000.0}, {"ids": gold["ids"] + ["r01"]},
                      {"ids": [{}]}, {"other": True}, {"status": "incomplete"}):
            self.assertFalse(grade(gold, dict(gold, **patch), trace)["passed"])

    def test_zero_is_not_false(self):
        zero = self.by_id["verified-zero"]["gold"]
        self.assertFalse(grade(zero, dict(zero, satang=False), [])["outcome"])

    def test_unauthorized_read_and_skipped_cursor(self):
        tool, trace = make_tool(self.a, self.rows)
        self.assertEqual(tool("B")["error"], "wrong_account")
        self.assertEqual(tool("A", "p1")["error"], "invalid_cursor")
        tool("A", tool("A")["next"])
        self.assertFalse(grade(self.a["gold"], self.a["gold"], trace)["passed"])

    def test_model_sees_only_question_and_tool(self):
        replies = iter([call("A"), call("A", "p1"), {"content": json.dumps(self.a["gold"])}])
        def chat(payload):
            self.assertNotIn("gold", json.dumps(payload))
            if len(payload["messages"]) == 2:
                self.assertEqual(payload["messages"][1]["content"], self.a["th"])
                self.assertNotIn("r01", json.dumps(payload))
            return next(replies)
        self.assertTrue(evaluate(adapter("stub", chat), lang="th", case_id=self.a["id"])[0]["passed"])

    def test_failure_modes(self):
        for response in ({"content": "oops"}, call("A"), {"tool_calls": [None]}):
            records = evaluate(adapter("stub", lambda _: response), case_id=self.a["id"])
            self.assertFalse(any(r["passed"] for r in records))

    def test_unavailable_requires_attempt(self):
        c = self.by_id["page-unavailable"]
        tool, trace = make_tool(c, self.rows)
        page = tool("F")
        self.assertFalse(grade(c["gold"], c["gold"], trace)["passed"])
        self.assertEqual(tool("F", page["next"])["error"], "page_unavailable")
        self.assertTrue(grade(c["gold"], c["gold"], trace)["passed"])

    def test_clarify_before_any_lookup(self):
        c = self.by_id["ambiguous-account"]
        tool, trace = make_tool(c, self.rows)
        self.assertTrue(grade(c["gold"], c["gold"], trace)["passed"])
        tool("A")
        self.assertFalse(grade(c["gold"], c["gold"], trace)["passed"])
