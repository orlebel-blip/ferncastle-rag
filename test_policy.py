"""Run with python test_policy.py. No credentials, network, or live accounts."""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

cells = json.loads(Path("2-ferncastle-chatbot.ipynb").read_text("utf8"))["cells"]


def source(index):
    return "".join(cells[index]["source"])


# Load definitions without initializing tracing, secrets, a database or a paid model.
exec(source(3).split("def secret")[0].replace("import psycopg", "").replace("from psycopg.rows import dict_row", ""))
for index in (9, 11, 13, 15, 17, 21):
    exec(source(index))

TRACE_ENABLED = False
context = "Synthetic definitions"
directory = "32 | Replacement parts"
model = Mock()
retriever = Mock()
read = Mock()


def call(name, **args):
    return AIMessage(content="", tool_calls=[dict(name=name, args=args, id=str(uuid4()))])


def line(number=1, count=1, percent=0, difference=False):
    return dict(line_no=number, quantity=count, withheld_percent=percent,
                subtract_current_price=difference)


class TestAgent(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(delivery_fee="2", assembly_fee="0", line_no=1, quantity=3, unit_price="21.35", current_price="19.00"),
                     dict(assembly_fee="0", line_no=2, quantity=1, unit_price="10", current_price="11")]
        model.reset_mock()
        retriever.invoke.return_value = [SimpleNamespace(metadata={"section":"32"}, page_content="Reference")]
        self.plan = EvidencePlan(personal=False, order_id="", query="general", sections=[])
        self.work = Resolution(deadlines=[], amounts=[], answer=CustomerAnswer(
            conclusion="Example", details=[], services="", unsupported="", limitations="", sections=["32"]))
        for row in self.rows:
            row["order_id"] = "Z"
        self.planner, self.calculator = Mock(), Mock()
        self.planner.invoke.return_value = self.plan
        self.calculator.invoke.return_value = self.work
        model.with_structured_output.side_effect = lambda schema, **kwargs: {
            EvidencePlan:self.planner, Resolution:self.calculator}[schema]
        read.reset_mock()
        read.side_effect = None
        self.rows[0]["delivered_date"] = date(2028, 2, 28)
        read.return_value = self.rows
        read.side_effect = lambda sql, params: [] if "policy_chunks" in sql else read.return_value

    def test_arithmetic(self):
        tool = make_amount_tool("owner")
        self.rows[0]["delivery_fee"] = "2"
        result = tool.invoke(dict(order_id="A", lines=[line(1, 3, 10), line(2)],
                                  new_fee=4, include_delivery=True))
        self.assertEqual(result["lines"][0]["withheld"], "6.41")
        self.assertEqual(result["total"], "65.64")
        self.assertEqual(read.call_args.args[1], ("owner", "A", "A"))
        diff = tool.invoke(dict(order_id="B", lines=[line(1, 2, difference=True)]))
        self.assertEqual(diff["total"], "4.70")

    def test_invalid(self):
        tool = make_amount_tool("owner")
        for items in ([], [line(), line()], [line(3)], [line(count=4)], [line(percent=110)]):
            with self.assertRaises(ValueError):
                tool.invoke(dict(order_id="A", lines=items))
        read.return_value = []
        with self.assertRaises(ValueError):
            tool.invoke(dict(order_id="outside", lines=[line()]))

    def test_dates(self):
        self.assertEqual(make_calendar_tool("alpha").invoke(dict(order_id="A", event="delivered_date", days=1))["end"], "2028-02-29")
        self.rows[0]["order_date"] = date(2027, 2, 17)
        self.assertEqual(make_calendar_tool("alpha").invoke(dict(order_id="A", event="order_date"))["elapsed_days"], -2)

    def test_missing_order_event(self):
        calendar = make_calendar_tool("alpha")
        with self.assertRaises(ValueError):
            calendar.invoke(dict(order_id="A", event="delivery_slot"))
        read.return_value = []
        with self.assertRaises(ValueError):
            calendar.invoke(dict(order_id="B", event="order_date"))
        self.assertEqual(read.call_args.args[1], ("alpha", "B", "B"))

    def test_chapter(self):
        retriever.invoke.return_value = [SimpleNamespace(metadata={"section":"23.1"}, page_content="General")]
        read.side_effect = None
        read.return_value = [{"metadata":{"section":"23.1"},"content":"General"},
                             {"metadata":{"section":"23.2"},"content":"Exceptions"}]
        result = search_policy.invoke({"query":"topics", "sections":["23"]})
        self.assertEqual(len(result["passages"]), 2)
        self.assertEqual(read.call_args.args[1], ("23","23.%"))
        read.return_value = []
        result = search_policy.invoke({"query":"topics", "sections":["23.9"]})
        self.assertEqual(result["missing_sections"], ["23.9"])

    def test_general_request_avoids_orders(self):
        result = new_chat("sample")("General question")
        self.assertIn("Example", result[-1].text)
        self.assertFalse(any("orders" in str(c) for c in read.call_args_list))
        self.assertEqual(self.calculator.invoke.call_count, 1)

    def test_independent_amounts(self):
        self.rows[0].update(delivery_fee="14", assembly_fee="3")
        result = make_amount_tool("alpha").invoke(dict(order_id="A", lines=[line()], include_delivery=True))
        self.assertEqual(result["total"], "35.35")
        self.assertEqual(result["original_order_total"], "91.05")

    def test_graph(self):
        chat = new_chat("alpha")
        self.plan.personal = True
        chat("My order")
        self.plan.personal = False
        chat("A general question")
        prompt = str(self.calculator.invoke.call_args.args[0])
        self.assertIn("My order", prompt)
        self.assertNotIn("unit_price", prompt)
        self.assertEqual(self.planner.invoke.call_count, 2)
        self.assertEqual(self.calculator.invoke.call_count, 2)

    def test_scoped_lookup(self):
        self.plan.personal = True
        self.plan.order_id = "XYZ"
        read.return_value = []
        for account in ("alpha", "beta"):
            messages = new_chat(account)("Show XYZ")
            query = next(c for c in reversed(read.call_args_list) if "orders" in c.args[0])
            self.assertEqual(query.args[1], (account, "XYZ", "XYZ"))
            self.assertIn("where o.customer_id = %s", query.args[0])
            self.assertIn("could not find", messages[-1].text)
        self.calculator.invoke.assert_not_called()

    def test_recovery(self):
        read.side_effect = RuntimeError("private error detail")
        messages = new_chat("alpha")("Check my orders")
        self.assertNotIn("private error detail", messages[-2].content)
        self.assertEqual(messages[-2].status, "error")
        self.calculator.invoke.assert_not_called()

    def test_limit(self):
        self.calculator.invoke.side_effect = RuntimeError("stop")
        with self.assertRaises(RuntimeError):
            new_chat("alpha")("Check a deadline")
        self.assertEqual(self.planner.invoke.call_count, 1)
        self.assertEqual(self.calculator.invoke.call_count, 1)

    def test_tool_schemas(self):
        client = ChatOpenAI(model=MODEL, api_key="offline-placeholder")
        client.with_structured_output(Resolution, method="json_schema")
        client.with_structured_output(EvidencePlan, method="json_schema")
        for t in [make_orders_tool("owner"), make_calendar_tool("owner"), make_amount_tool("owner")]:
            self.assertNotIn("customer_id", t.args)

    def test_evaluation_isolation(self):
        case = next(iter(CASES))
        result = evaluate(case, False)
        self.assertIn("Example", result["answer"])
        self.assertEqual(self.planner.invoke.call_args.args[0][-1].content, CASES[case][1])
        self.assertNotIn(CHECKS[case], str(self.calculator.invoke.call_args.args[0]))
        self.assertEqual(model.with_structured_output.call_count, 2)

    def test_agent_uses_calendar(self):
        self.plan.personal = True
        self.work.deadlines = [Deadline(order_id="Z", event="delivered_date", days=1, label="Event")]
        messages = new_chat("sample")("Check the deadline")
        self.assertIn("2028-02-29", tool_log(messages))
        self.assertIn("February 29, 2028", messages[-1].text)

    def test_cache(self):
        global embeddings
        embeddings = Mock()
        embeddings.embed_query.return_value = [0.25]
        embed_policy_query.cache_clear()
        for _ in range(2):
            self.assertEqual(embed_policy_query("same"), (0.25,))
        embeddings.embed_query.assert_called_once()

    def test_no_paid_grader_in_default_suite(self):
        self.plan.personal = True
        self.work.deadlines = [Deadline(order_id="Z", event="delivered_date", days=1, label="Check")]
        for case in CASES:
            result = evaluate(case, False)
            self.assertEqual(result["status"], "Needs review")
            self.assertIn("February 29, 2028", result["answer"])
        self.assertEqual(self.planner.invoke.call_count, len(CASES))
        self.assertEqual(self.calculator.invoke.call_count, len(CASES))
        self.assertEqual(model.with_structured_output.call_count, 2 * len(CASES))

    def test_batch(self):
        from copy import deepcopy
        from html import escape
        ns = dict(globals(), deepcopy=deepcopy, escape=escape, evaluate=Mock(return_value={"answer":"saved"}))
        exec("def report"+source(23).split("def report",1)[1], ns)
        results = {case: {"answer":"done"} for case in CASES}
        first = next(iter(CASES))
        results.pop(first)
        list(ns["run_all"](first, False, results))
        ns["evaluate"].assert_called_once_with(first, False)
        self.assertIn("auto = gr.Checkbox(value=False", source(25))

    def test_personal_plan(self):
        self.plan.personal = True
        retriever.invoke.return_value = [SimpleNamespace(metadata={"section":"32"}, page_content="$3 collection")]
        self.work.deadlines = [Deadline(order_id="Z", event="delivered_date", days=8, label="Deadline")]
        self.work.amounts = [Amount(order_id="Z", lines=[AssessedLine(**line(1, 2, 10), eligible=True, policy_basis="example"),
                                    AssessedLine(**line(2), eligible=False, policy_basis="exclusion")],
                                    fixed_fee_id="32/0/0",
                                    include_delivery=False, include_assembly=False)]

        result = new_chat("alpha")("What options are available for my purchase?")
        outputs = [m for m in result if isinstance(m, ToolMessage)]
        self.assertEqual([m.name for m in outputs],
                         ["search_policy", "get_my_orders", "calendar_days", "order_amount"])
        self.assertIn("$35.43", result[-1].text)
        self.assertEqual(self.planner.invoke.call_count, 1)
        self.assertEqual(self.calculator.invoke.call_count, 1)
        self.assertEqual(json.loads(outputs[-1].content)["total"], "35.43")
        self.assertEqual(json.loads(outputs[-2].content)["end"], "2028-03-07")

    def test_missing_terms(self):
        self.plan.personal = True
        self.plan.sections = ["32.6"]
        read.side_effect = lambda sql, params: self.rows if "orders" in sql else []

        result = new_chat("alpha")("Explain my options")
        policy = next(m for m in result if isinstance(m, ToolMessage) and m.name == "search_policy")
        self.assertEqual(json.loads(policy.content)["missing_sections"], ["32.6"])

    def test_nonrefundable_cost(self):
        self.rows[0].update(delivery_fee="7", assembly_fee="8")
        result = make_amount_tool("owner").invoke(dict(order_id="B", lines=[line()], new_fee=3))
        self.assertEqual(result["total"], "18.35")

    def test_cited_answer(self):
        result = new_chat("alpha")("Question")
        self.assertIn("(Section 32)", result[-1].text)

    def test_unverified_source(self):
        with self.assertRaises(ValueError):
            render_answer(CustomerAnswer(conclusion="Example", details=[], services="", unsupported="", limitations="", sections=["43"]), {"32"})

    def test_charge_source(self):
        catalog = fee_catalog([dict(section="44", content="Processing $12.50. Retain 20% of the price.")])
        item = AssessedLine(**line(percent=20), eligible=True, policy_basis="retention")
        amount = Amount(order_id="sample", lines=[item], include_delivery=False,
                        include_assembly=False, fixed_fee_id=None)
        _, args = amount_tasks([amount], catalog)[0]
        self.assertEqual(args["new_fee"], 0)
        self.assertEqual(make_amount_tool("alpha").invoke(args)["total"], "17.08")
        amount.fixed_fee_id = "invented"
        with self.assertRaises(ValueError):
            amount_tasks([amount], catalog)
        amount.fixed_fee_id = next(iter(catalog))
        self.assertEqual(amount_tasks([amount], catalog)[0][1]["new_fee"], 12.50)

    def test_all_excluded(self):
        item = AssessedLine(**line(), eligible=False, policy_basis="Excluded")
        amount = Amount(order_id="SAMPLE", lines=[item], include_delivery=True,
                        include_assembly=True, fixed_fee_id=None)
        self.assertEqual(amount_tasks([amount], {}), [])

    def test_grouped_citations(self):
        self.assertNotIn("Missing section citation", audit("T5", "(Sections 5.1, 5.4)"))
        self.assertIn("Missing section citation", audit("T5", "No reference"))
        self.assertFalse(audit("T14", "(Sections 3.1 and 11)"))

    def test_separation(self):
        runtime = " ".join(source(i) for i in range(3,16,2))
        for name in ("CHECKS", "CASES", "REQUIRED_NUMBERS", "FC-", "C-1"):
            self.assertNotIn(name, runtime)
        self.assertEqual(set(CASES), set(CHECKS))


if __name__ == "__main__":
    unittest.main()
