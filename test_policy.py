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
        self.rows = [dict(line_no=1, quantity=3, unit_price="21.35", current_price="19.00"),
                     dict(line_no=2, quantity=1, unit_price="10", current_price="11")]
        model.reset_mock()
        read.reset_mock()
        read.side_effect = None
        self.rows[0]["delivered_date"] = date(2028, 2, 28)
        read.return_value = self.rows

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
        read.return_value = [{"section":"23.1","content":"General"}, {"section":"23.2","content":"Exceptions"}]
        self.assertEqual(len(json.loads(read_section.invoke({"section":"23"}))), 2)
        self.assertEqual(read.call_args.args[1], ("23","23.%"))
        read.return_value = []
        with self.assertRaises(ValueError):
            read_section.invoke({"section":"23.9"})

    def test_recalculate(self):
        retriever.invoke.return_value = [SimpleNamespace(metadata={"section":"35"}, page_content="Example")]
        read.side_effect = lambda sql, params: self.rows if "orders" in sql else []
        amount = lambda fee: call("order_amount", order_id="A", lines=[line()], new_fee=fee)
        model.bind_tools.return_value.invoke.side_effect = [
            amount(0), amount(0), AIMessage(content="Draft"), AIMessage(content="Net $18.35"),
            amount(3), AIMessage(content="Draft"), AIMessage(content="Net $18.35")]
        messages = new_chat("sample")("How much is due?")
        self.assertEqual([m.name for m in messages if isinstance(m, ToolMessage)],
                         ["search_policy", "order_amount", "order_amount"])
        self.assertEqual(messages[-1].text,"Net $18.35")

    def test_graph(self):
        retriever.invoke.return_value = [SimpleNamespace(metadata={"section":"32"}, page_content="See 44")]
        read.return_value = [{"content":"Example policy", "metadata":{"section":"32.3"}}]
        model.bind_tools.return_value.invoke.side_effect = [
            call("search_policy", query="replacement parts"), call("read_section", section="44"),
            AIMessage(content="Draft"), AIMessage(content="Done"), AIMessage(content="Draft"), AIMessage(content="Follow-up")]
        chat = new_chat("alpha")
        result = chat("Are spare parts available?")
        self.assertEqual([m.name for m in result if isinstance(m, ToolMessage)],
                         ["search_policy", "read_section"])
        self.assertIn("32.3", result[2].content)
        self.assertIn("Example policy", result[-2].content)
        self.assertEqual(result[-1].text, "Done")
        self.assertEqual(len(chat("And next year?")), len(result)+2)

    def test_scoped_lookup(self):
        read.return_value = []
        for account in ("alpha", "beta"):
            model.bind_tools.return_value.invoke.side_effect = [
                call("get_my_orders", order_id="XYZ"), AIMessage(content="Draft"), AIMessage(content="Unknown")]
            messages = new_chat(account)("Show XYZ")
            self.assertEqual(len(messages), 4)
            self.assertEqual(read.call_args.args[1], (account, "XYZ", "XYZ"))
            self.assertIn("where o.customer_id = %s", read.call_args.args[0])
            self.assertEqual(messages[-2].content, "[]")

    def test_recovery(self):
        read.side_effect = RuntimeError("private error detail")
        model.bind_tools.return_value.invoke.side_effect = [
            call("get_my_orders"), AIMessage(content="Draft"), AIMessage(content="Unavailable")]
        messages = new_chat("alpha")("Check my orders")
        self.assertNotIn("private error detail", messages[-2].content)
        self.assertEqual(messages[-2].status, "error")

    def test_limit(self):
        model.bind_tools.return_value.invoke.side_effect = [
            call("calendar_days", order_id="A", event="delivered_date") for _ in range(10)]
        result = new_chat("alpha")("Look up the date")
        self.assertIn("could not verify", result[-1].text)

    def test_tool_schemas(self):
        client = ChatOpenAI(model=MODEL, api_key="offline-placeholder")
        tools = [search_policy, read_section, make_orders_tool("owner"),
                 make_calendar_tool("owner"), make_amount_tool("owner")]
        schemas = client.bind_tools(tools).kwargs["tools"]
        self.assertEqual(len(schemas), len(tools))
        for schema in schemas:
            self.assertNotIn("customer_id", schema["function"]["parameters"]["properties"])

    def test_evaluation_isolation(self):
        model.bind_tools.return_value.invoke.side_effect = [AIMessage(content="Draft"), AIMessage(content="Example")]
        case = next(iter(CASES))
        result = evaluate(case, False)
        self.assertEqual(result["answer"], "Example")
        prompt = model.bind_tools.return_value.invoke.call_args.args[0]
        self.assertEqual(prompt[-3].content, CASES[case][1])
        self.assertNotIn(CHECKS[case], str(prompt))

    def test_review_uses_tools(self):
        model.bind_tools.return_value.invoke.side_effect = [
            AIMessage(content="Unverified"), call("calendar_days", order_id="A", event="delivered_date", days=1),
            AIMessage(content="Draft"), AIMessage(content="Verified")]
        messages = new_chat("sample")("What day came before March 1, 2028?")
        self.assertEqual(len(messages), 4)
        self.assertIn("2028-02-29", messages[-2].content)
        self.assertEqual(messages[-1].text, "Verified")

    def test_nonrefundable_cost(self):
        self.rows[0].update(delivery_fee="7", assembly_fee="8")
        result = make_amount_tool("owner").invoke(dict(order_id="B", lines=[line()], new_fee=3))
        self.assertEqual(result["total"], "18.35")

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
