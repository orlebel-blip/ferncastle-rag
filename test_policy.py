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
    return dict(line_no=number, quantity=count, eligible=True, rule_id="32", basis="Standard purchase", withheld_percent=percent,
                subtract_current_price=difference)


class TestAgent(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(delivery_fee="2", assembly_fee="0", line_no=1, quantity=3, unit_price="21.35", current_price="19.00"),
                     dict(assembly_fee="0", line_no=2, quantity=1, unit_price="10", current_price="11")]
        model.reset_mock()
        retriever.invoke.reset_mock(side_effect=True)
        retriever.invoke.return_value = [SimpleNamespace(metadata={"section":"32"}, page_content="Reference")]
        self.agent = Mock()
        model.bind_tools.return_value = self.agent
        model.bind.return_value = model
        self.agent.invoke.return_value = AIMessage(content="Done")
        model.invoke.return_value = AIMessage(content="Final")
        model.invoke.side_effect = lambda _: AIMessage(content="Final")
        for row in self.rows:
            row["order_id"] = "Z"
        read.reset_mock()
        read.side_effect = None
        self.rows[0]["delivered_date"] = date(2028, 2, 28)
        read.return_value = self.rows
        read.side_effect = lambda sql, params: [] if "policy_chunks" in sql else read.return_value

    def test_arithmetic(self):
        tool = make_amount_tool("owner")
        self.rows[0]["delivery_fee"] = "2"
        result = tool.invoke(dict(sources=["32"],order_id="A", lines=[line(1, 3, 10), line(2)],
                                  new_fee=4, include_delivery=True))
        self.assertEqual(result["lines"][0]["withheld"], "6.41")
        self.assertEqual(result["total"], "65.64")
        self.assertEqual(read.call_args.args[1], ("owner", "A", "A"))
        diff = tool.invoke(dict(sources=["32"],order_id="B", lines=[line(1, 2, difference=True)]))
        self.assertEqual(diff["total"], "4.70")

    def test_invalid(self):
        tool = make_amount_tool("owner")
        for items in ([], [line(), line()], [line(3)], [line(count=4)], [line(percent=110)]):
            with self.assertRaises(ValueError):
                tool.invoke(dict(sources=["32"],order_id="A", lines=items))
        read.return_value = []
        with self.assertRaises(ValueError):
            tool.invoke(dict(sources=["32"],order_id="outside", lines=[line()]))

    def test_dates(self):
        self.assertEqual(make_calendar_tool("alpha").invoke(dict(sources=["32"],order_id="A", purpose="deadline", event="delivered_date", days=1))["end"], "2028-02-29")
        self.rows[0]["order_date"] = date(2027, 2, 17)
        self.assertEqual(make_calendar_tool("alpha").invoke(dict(sources=["32"],order_id="A", purpose="event", event="order_date"))["elapsed_days"], -2)

    def test_missing_order_event(self):
        calendar = make_calendar_tool("alpha")
        with self.assertRaises(ValueError):
            calendar.invoke(dict(sources=["32"],order_id="A", purpose="deadline", event="delivery_slot"))
        read.return_value = []
        with self.assertRaises(ValueError):
            calendar.invoke(dict(sources=["32"],order_id="B", purpose="event", event="order_date"))
        self.assertEqual(read.call_args.args[1], ("alpha", "B", "B"))

    def test_independent_amounts(self):
        self.rows[0].update(delivery_fee="14", assembly_fee="3")
        result = make_amount_tool("alpha").invoke(dict(sources=["32"],order_id="A", lines=[line()], include_delivery=True))
        self.assertEqual(result["total"], "35.35")
        self.assertEqual(result["original_order_total"], "91.05")

    def test_cache(self):
        global embeddings
        embeddings = Mock()
        embeddings.embed_query.return_value = [0.25]
        embed_policy_query.cache_clear()
        for _ in range(2):
            self.assertEqual(embed_policy_query("same"), (0.25,))
        embeddings.embed_query.assert_called_once()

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

    def test_nonrefundable_cost(self):
        self.rows[0].update(delivery_fee="7", assembly_fee="8")
        result = make_amount_tool("owner").invoke(dict(sources=["32"],order_id="B", lines=[line()], new_fee=3))
        self.assertEqual(result["total"], "18.35")

    def test_incomplete_review(self):
        case = next(k for k in CASES if len(FACTS[k]) == 2)
        reviewer = Mock()
        model.with_structured_output.side_effect = lambda schema: reviewer
        for ids in ([1],[1,1],[1,2,3],[1,2,2],[]):
            reviewer.invoke.return_value = Review(facts=[FactReview(fact_id=i,supported=True,evidence_lines=[1])
                                                          for i in ids], contradictions=[])
            self.assertNotEqual(assess(case,"Unable to locate it.")[0],"Suggested Pass")

    def test_separation(self):
        runtime = " ".join(source(i) for i in range(3,16,2))
        for name in ("CHECKS", "CASES", "REQUIRED_NUMBERS", "FC-", "C-1"):
            self.assertNotIn(name, runtime)
        self.assertEqual(set(CASES), set(CHECKS))


    def test_tools(self):
        new_chat("alpha")
        tools = model.bind_tools.call_args.args[0]
        self.assertEqual({x.name for x in tools},
                         {"search_policy","get_my_orders","calendar_days","order_amount"})
        for x in tools:
            self.assertNotIn("customer_id",x.args)
        from langchain_core.utils.function_calling import convert_to_openai_tool
        for x in tools:
            self.assertTrue(convert_to_openai_tool(x)["function"]["parameters"])

    def test_read_scope(self):
        read.side_effect = lambda sql,params: []
        for customer in ("alpha","beta"):
            for factory,kwargs in [(make_orders_tool,{}),(make_calendar_tool,{"event":"order_date","purpose":"event"}),
                                   (make_amount_tool,{"lines":[line()]})]:
                tool = factory(customer)
                args = dict(sources=["32"],order_id="foreign", customer_id="intruder", **kwargs)
                if not kwargs:
                    self.assertEqual(tool.invoke(args),"[]")
                else:
                    with self.assertRaises(ValueError):
                        tool.invoke(args)
                sql,params = read.call_args.args
                self.assertIn("where o.customer_id = %s",sql.lower())
                self.assertEqual(params,(customer,"foreign","foreign"))
                self.assertNotIn("foreign",sql)
        self.assertIn("db.read_only = True",source(5))
        self.assertIn("as has_note",source(11))

    def test_search(self):
        self.assertIn("as_retriever",source(9))
        self.assertEqual(search_policy.invoke({"query":"terms"}),"[Section 32] Reference")
        retriever.invoke.assert_called_with("terms")

    def test_linked_sections_one_hop(self):
        doc = Document(page_content="See Section 42 and the fee in 81.2. Pay in 3 parts.",
                       metadata={"source":"example.pdf", "section":"33.1"})
        retriever.invoke.return_value = [doc]
        read.side_effect = None
        read.return_value = [
            {"metadata":{"section":"42.1"}, "content":"See Section 33."},
            {"metadata":{"section":"42.1"}, "content":"See Section 33."},
            {"metadata":{"section":"81.2"}, "content":"Terms apply."}]
        msg = search_policy.invoke(dict(type="tool_call", name="search_policy",
                                        args={"query":"example"}, id="abc"))
        self.assertEqual(read.call_args.args[1], ("example.pdf", ["42","81.2"]))
        self.assertEqual(msg.artifact, ["33.1", "42.1", "81.2"])
        self.assertEqual(msg.content.count("See Section 33."), 1)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(retriever.invoke.call_count, 1)

    def test_bounded_links(self):
        doc = Document(page_content="Section 45", metadata={"source":"example", "section":"22"})
        read.side_effect = None
        read.return_value = [{"metadata":{"section":f"45.{i}"}, "content":"Text"} for i in range(20)]
        self.assertEqual(len(linked_passages([doc])), 8)

    def test_expired_period_gets_one_alternative_search(self):
        self.rows[0]["delivered_date"] = TODAY - timedelta(days=17)
        self.agent.invoke.side_effect = [
            call("calendar_days", order_id="Z", purpose="deadline", event="delivered_date", sources=["32"], days=4),
            call("calendar_days", order_id="Z", purpose="deadline", event="delivered_date", sources=["32"], days=8),
            AIMessage(content="Done")]
        messages = new_chat("owner")("A late request")
        self.assertEqual(retriever.invoke.call_count, 2)
        self.assertIn("Alternative", retriever.invoke.call_args.args[0])
        self.assertEqual(self.agent.invoke.call_args_list[1].args[0][-1].name, "search_policy")
        self.assertEqual(messages[-1].text, "Done")

    def test_active_period_skips_extra_search(self):
        self.rows[0]["delivered_date"] = TODAY - timedelta(days=4)
        self.agent.invoke.side_effect = [
            call("calendar_days", order_id="Z", purpose="deadline", event="delivered_date", sources=["32"], days=4),
            AIMessage(content="Done")]
        new_chat("owner")("Check deadline")
        self.assertEqual(retriever.invoke.call_count, 1)

    def test_waiting_period_is_not_a_missed_deadline(self):
        self.rows[0]["delivered_date"] = TODAY - timedelta(days=16)
        self.agent.invoke.side_effect = [
            AIMessage(content="", tool_calls=[
                dict(name="calendar_days", id=purpose, args=dict(order_id="Z",
                     purpose=purpose, event="delivered_date", sources=["32"], days=days))
                for purpose, days in [("opening", 8), ("deadline", 21)]]),
            AIMessage(content="Available")]
        messages = new_chat("owner")("When can I apply?")
        results = [json.loads(m.content) for m in messages
                   if isinstance(m, ToolMessage) and m.name == "calendar_days"]
        self.assertTrue(results[0]["opened"])
        self.assertEqual(results[1]["days_until_end"], 5)
        self.assertEqual(retriever.invoke.call_count, 1)

    def test_event_and_unreached_opening(self):
        self.rows[0]["delivered_date"] = TODAY - timedelta(days=2)
        tool = make_calendar_tool("owner")
        for purpose, days in [("event", 0), ("opening", 8)]:
            msg = tool.invoke(dict(name="calendar_days", type="tool_call", id="example",
                args=dict(order_id="Z", event="delivered_date", sources=["32"],
                          purpose=purpose, days=days)))
            self.assertFalse(msg.artifact)
            if purpose == "opening":
                self.assertFalse(json.loads(msg.content)["opened"])

    def test_parent_section_is_not_a_wildcard(self):
        allowed = {"42.3", "55.1"}
        for ref in ("(Section 42)", "(Sections 42, 55.1)"):
            self.assertEqual(render_answer(ref, allowed), ref)
        for ref in ("(Section 42.4)", "(Section 4)", "(Section 55.12)"):
            self.assertIn("couldn't verify", render_answer(ref, allowed))

    def test_structured_response_in_one_call(self):
        answer = SupportAnswer(relevant_details="", decision="Eligible.", sources=["32", "32"])
        self.agent.invoke.return_value = AIMessage(content=answer.model_dump_json())
        result = new_chat("owner")("Check eligibility")
        self.assertEqual(result[-1].text,
                         "Eligible.\n\n(Section 32)")
        self.assertEqual(self.agent.invoke.call_count, 1)
        model.invoke.assert_not_called()
        self.assertEqual(model.bind_tools.call_args.kwargs["text"], ANSWER_FORMAT)
        self.assertEqual(model.bind.call_args.kwargs["text"], ANSWER_FORMAT)
        answer.sources = ["32", "83"]
        self.assertIn("couldn't verify", render_answer(answer.model_dump_json(), {"32"}))

    def test_latest_estimate_only(self):
        self.agent.invoke.side_effect = [
            call("order_amount", sources=["32"], order_id="Z", lines=[line()]),
            call("order_amount", sources=["32"], order_id="Z", lines=[line(1, 3, 10)], new_fee=3),
            AIMessage(content=SupportAnswer(relevant_details="", decision="Eligible.",
                                            sources=["32"]).model_dump_json())]
        result = new_chat("owner")("Estimate")[-1].text
        self.assertEqual(result.count("Total:"), 1)
        for part in ("10% ($6.41)", "Delivery: $2.00 (not included in refund)", "−$3.00", "$54.64"):
            self.assertIn(part, result)
        self.assertNotIn("calculation_id", self.agent.invoke.call_args.args[0][-1].content)

    def test_elapsed_and_date_display(self):
        self.rows[0]["delivered_date"] = TODAY - timedelta(days=17)
        self.agent.invoke.side_effect = [
            call("calendar_days", order_id="Z", event="delivered_date", sources=["32"], purpose="deadline", days=24),
            AIMessage(content=SupportAnswer(relevant_details="", decision="Still open.", sources=["32"]).model_dump_json())]
        result = new_chat("owner")("When?")[-1].text
        self.assertIn("17 days ago", result)
        self.assertIn("Monday, 2027-02-22", result)

    def test_distinct_calendar_origins(self):
        self.rows[0].update(order_date=date(2026, 11, 17), delivery_slot=date(2026, 11, 25),
                            delivered_date=date(2026, 12, 2))
        tool = make_calendar_tool("owner")
        for event, end in [("order_date", "2026-11-23"), ("delivery_slot", "2026-12-01"),
                           ("delivered_date", "2026-12-08")]:
            with self.subTest(event=event):
                result = tool.invoke(dict(order_id="Z", event=event, sources=["32"], purpose="deadline", days=6))
                self.assertEqual(result["end"], end)
                self.assertEqual(result["event"], event)
        self.rows[0]["delivered_date"] = None
        with self.assertRaisesRegex(ValueError, "unavailable"):
            tool.invoke(dict(order_id="Z", event="delivered_date", sources=["32"], purpose="deadline", days=6))

    def test_event_schema_explains_each_origin(self):
        event = make_calendar_tool("owner").args["event"]
        self.assertEqual(set(event["enum"]), {"order_date", "delivered_date", "delivery_slot"})
        for term in event["enum"]:
            self.assertIn(term, event["description"])

    def test_conditional_answer_and_unknown_topic(self):
        answer = SupportAnswer(decision="An exchange may be possible. The benefit is unspecified.",
            relevant_details="If the item is intact, contact support. Please confirm its condition.",
            sources=["32"])
        self.agent.invoke.return_value = AIMessage(content=answer.model_dump_json())
        text = new_chat("owner")("Can I exchange this and use my benefit?")[-1].text
        self.assertIn(answer.decision, text)
        self.assertIn(answer.relevant_details, text)
        self.assertEqual(self.agent.invoke.call_count, 1)

    def test_fixed_charge_with_calendar_and_no_amount_tool(self):
        self.rows[0]["delivery_slot"] = TODAY + timedelta(days=1)
        self.agent.invoke.side_effect = [
            call("calendar_days", order_id="A", event="delivery_slot", sources=["32"], purpose="deadline", days=-3),
            AIMessage(content=SupportAnswer(decision="A charge applies.", relevant_details="The fee is $27.",
                                            sources=["32"]).model_dump_json())]
        text = new_chat("owner")("Move it")[-1].text
        self.assertIn("in 1 day)", text)
        self.assertIn("$27", text)
        self.assertIn("Deadline:", text)

    def test_dates_and_amounts_across_orders(self):
        self.rows[0]["order_date"] = TODAY - timedelta(days=19)
        def deadline(order, days, option):
            return call("calendar_days", order_id=order, event="order_date", sources=["32"],
                        purpose="deadline", days=days, option=option)
        self.agent.invoke.side_effect = [
            AIMessage(content="", tool_calls=[c.tool_calls[0] for c in [
                deadline("A", 20, "Credit"), deadline("B", 21, "Credit"),
                deadline("A", 25, "Exchange")]]),
            AIMessage(content="", tool_calls=[deadline("A", 22, "Credit").tool_calls[0],
                call("order_amount", order_id="B", sources=["32"], lines=[line(1), line(2)],
                     whole_order=True, new_fee=3).tool_calls[0]]),
            AIMessage(content=SupportAnswer(decision="Options.", relevant_details="", sources=[]).model_dump_json())]
        text = new_chat("owner")("Compare")[-1].text
        self.assertEqual(text.count("Deadline:"), 3)
        self.assertEqual(text.count("19 days ago"), 2)
        self.assertNotIn("2027-02-16", text)
        for part in ("2027-02-17", "2027-02-18", "2027-02-21", "Original order total: $76.05",
                     "−$3.00", "(Section 32)"):
            self.assertIn(part, text)

    def test_separate_remedies_and_failed_attempt(self):
        tool = make_amount_tool("owner")
        def estimate(label, fee):
            return tool.invoke(dict(name="order_amount", type="tool_call", id=str(uuid4()),
                args=dict(order_id="Z", sources=["32"], lines=[line()], new_fee=fee, option=label)))
        failed = ToolMessage(content="Unavailable", name="order_amount", status="error", tool_call_id="bad")
        results = current_results([estimate("Exchange", 1), estimate("Return", 2), estimate("Return", 4), failed])
        self.assertEqual([r["charge"] for r in results], ["1.00", "4.00"])

    def test_same_option_on_distinct_items(self):
        tool = make_amount_tool("owner")
        messages = [tool.invoke(dict(name="order_amount", type="tool_call", id=str(uuid4()),
            args=dict(order_id="Z", sources=["32"], lines=[line(i)], option="Return"))) for i in (1, 2)]
        self.assertEqual([d["total"] for d in current_results(messages)], ["21.35", "10.00"])

    def test_conditions_with_amounts_survive(self):
        result = make_amount_tool("owner").invoke(dict(order_id="Z", sources=["32"], lines=[line()], new_fee=3))
        detail = "The $18.35 estimate after the −$3 fee applies only if the item is complete."
        answer = SupportAnswer(decision="Check the condition.", relevant_details=detail,
                               sources=["32"])
        self.assertIn(detail, render_answer(answer.model_dump_json(), {"32"}, [result]))

    def test_relevant_details_survive(self):
        for detail in ("Sent. Installation booked.", "Excludes accidental damage.", "Price paid: $35."):
            answer = SupportAnswer(decision="Confirmed.", relevant_details=detail, sources=["32"])
            self.assertIn(detail, render_answer(answer.model_dump_json(), {"32"}))

    def test_failed_calculation_not_displayed(self):
        msg = ToolMessage(content="failed", name="order_amount", status="error", tool_call_id="a")
        self.assertEqual(current_results([msg]), [])

    def test_grouped_orders(self):
        read.return_value = [dict(order_id="A", line_no=1), dict(order_id="A", line_no=2),
                             dict(order_id="B", line_no=1)]
        orders = json.loads(make_orders_tool("owner").invoke({}))
        self.assertEqual([(o["order_id"], len(o["items"])) for o in orders], [("A", 2), ("B", 1)])

    def test_eligibility_before_fees(self):
        excluded = dict(line(1), eligible=False, basis="Not covered", rule_id="48")
        self.rows[0]["assembly_fee"] = "8"
        args = dict(order_id="Z", whole_order=True, lines=[excluded, line(2)],
                    sources=["32","48"], include_assembly=True, new_fee=2)
        tool = make_amount_tool("owner")
        result = tool.invoke(args)
        self.assertEqual(result["total"], "8.00")
        self.assertEqual([x["line"] for x in result["lines"]], [2])
        self.assertEqual(result["decisions"][0]["rule_id"], "48")
        self.assertEqual(result["assembly_credit"], "0.00")
        for change in (dict(lines=[line()]), dict(sources=["32"])):
            with self.assertRaises(ValueError):
                tool.invoke({**args, **change})

    def test_no_eligible_items_no_shared_charge(self):
        result = make_amount_tool("owner").invoke(dict(order_id="Z", sources=["32"],
            lines=[dict(line(), eligible=False)], include_delivery=True, new_fee=3))
        self.assertEqual(result["total"], "0.00")
        self.assertEqual(result["charge"], "0.00")

    def test_missing_retrieval(self):
        retriever.invoke.side_effect = [[], RuntimeError("unavailable")]
        for _ in range(2):
            messages = new_chat("owner")("Question")
            self.assertIn("couldn't retrieve", messages[-1].text)
        self.agent.invoke.assert_not_called()
        model.invoke.assert_not_called()
        self.assertEqual(read.call_count, 2)
        self.assertTrue(all(c.args[1] == ("owner", "", "") for c in read.call_args_list))

    def test_source_before_execution(self):
        for sources in ([], ["32", "97"], ["97"]):
            for name, args in [("order_amount", dict(lines=[line()])),
                               ("calendar_days", dict(purpose="deadline", event="delivered_date", days=2))]:
                self.agent.invoke.return_value = call(name, order_id="Z", sources=sources, **args)
                messages = new_chat("owner")("Question")
                self.assertIn("couldn't verify", messages[-1].text)
                self.assertEqual([m.name for m in messages if isinstance(m, ToolMessage)], ["search_policy", "get_my_orders"])
        self.assertEqual(read.call_count, 6)
        self.assertTrue(all(c.args[1] == ("owner", "", "") for c in read.call_args_list))

    def test_pending_search_cannot_authorize_calculation(self):
        self.agent.invoke.return_value = AIMessage(content="", tool_calls=[
            dict(name="search_policy", args={"query":"exception"}, id="a"),
            dict(name="calendar_days", args=dict(order_id="Z", purpose="deadline", event="delivered_date",
                                                 days=2, sources=["97"]), id="b")])
        messages = new_chat("owner")("Question")
        self.assertIn("couldn't verify", messages[-1].text)
        self.assertEqual(read.call_count, 1)
        self.assertTrue(all(c.args[1] == ("owner", "", "") for c in read.call_args_list))

    def test_grouped_references(self):
        for text in ("(Sections **5.1, 5.4**)", "(Sections 5.1, 5.4)", "(Section 5.1) (Section 5.4)",
                     "sections 5.1 and 5.4", "[5.1, 5.4]"):
            self.assertEqual(cited_sections(text), {"5.1", "5.4"})
        self.assertEqual(cited_sections("Refund $12.34 on 2027-02-15."), set())

    def test_shared_and_retrieved_references(self):
        from unittest.mock import patch
        with patch.dict(system_message.__globals__, {"context": "8.2 Definitions"}):
            for citation in ("(Sections 32, 8.2)", "(Sections 32, 8.2, 9.7)"):
                self.agent.invoke.return_value = AIMessage(content=citation)
                result = new_chat("owner")("Question")[-1].text
                if "9.7" in citation:
                    self.assertIn("couldn't verify", result)
                else:
                    self.assertEqual(result, citation)

    def test_followup_sources(self):
        retriever.invoke.side_effect = [[SimpleNamespace(metadata={"section": x}, page_content="Rule")]
                                        for x in ("32", "97", "32")]
        self.agent.invoke.side_effect = [call("search_policy", query="exception"),
                                         AIMessage(content="Allowed (Section 97)"),
                                         AIMessage(content="Unsupported (Sections 32 and 97)")]
        chat = new_chat("owner")
        self.assertEqual(chat("Question")[-1].text, "Allowed (Section 97)")
        self.assertIn("couldn't verify", chat("Follow up")[-1].text)

    def test_scoped_orders_before_first_answer(self):
        self.rows[0].update(order_date=date(2030, 1, 1), delivery_slot=date(2030, 1, 3))
        new_chat("owner")("The item I bought does not fit.")
        first = self.agent.invoke.call_args_list[0].args[0]
        data = {m.name: m.content for m in first if isinstance(m, ToolMessage)}
        self.assertEqual(set(data), {"search_policy", "get_my_orders"})
        order = json.loads(data["get_my_orders"])[0]
        self.assertEqual(order["order_date_weekday"], "Tuesday")
        self.assertEqual(order["delivery_slot_weekday"], "Thursday")
        self.assertEqual(order["delivered_date_weekday"], "Monday")
        self.assertEqual(read.call_args.args[1], ("owner", "", ""))

    def test_multi_step(self):
        self.agent.invoke.side_effect = [
            AIMessage(content="",tool_calls=[
                dict(name="search_policy",args={"query":"terms"},id="a"),
                dict(name="get_my_orders",args={"order_id":"Z"},id="b")]),
            call("order_amount",sources=["32"],order_id="Z",lines=[line()],new_fee=3),
            AIMessage(content="One response (Section 32)")]
        messages = new_chat("alpha")("My order")
        self.assertEqual(messages[-1].text,"One response (Section 32)")
        self.assertIn("18.35",tool_log(messages))
        self.assertIn("Reference",tool_log(messages))
        self.assertIn("get_my_orders",tool_log(messages))
        self.assertEqual(self.agent.invoke.call_count,3)

    def test_limit(self):
        self.agent.invoke.side_effect = lambda _:call("get_my_orders")
        chat = new_chat("alpha")
        for i in (1,2):
            messages = chat("Question")
            self.assertEqual(messages[-1].text,"Final")
            self.assertEqual(self.agent.invoke.call_count,i*(MAX_TOOL_ROUNDS-1))
            self.assertEqual(model.invoke.call_count,i)
            self.assertEqual(len([m for m in messages if isinstance(m,ToolMessage)]),i*(MAX_TOOL_ROUNDS+1))

    def test_large_batch(self):
        calls=[dict(name="get_my_orders",args={},id=str(i)) for i in range(MAX_CALLS_PER_ROUND+1)]
        self.agent.invoke.return_value=AIMessage(content="",tool_calls=calls)
        self.assertIn("narrow",new_chat("owner")("Request")[-1].text)
        self.assertEqual(read.call_count, 1)
        self.assertTrue(all(c.args[1] == ("owner", "", "") for c in read.call_args_list))

    def test_error(self):
        read.side_effect=RuntimeError("secret")
        self.agent.invoke.side_effect=[call("get_my_orders"),AIMessage(content="Unavailable")]
        messages=new_chat("owner")("Question")
        self.assertNotIn("secret",tool_log(messages))
        self.assertIn("failed",tool_log(messages))

    def test_memory_and_grading_boundary(self):
        chat=new_chat("alpha")
        chat("Earlier question")
        chat("Follow up")
        self.assertIn("Earlier question",str(self.agent.invoke.call_args))
        new_chat("beta")("Fresh question")
        self.assertNotIn("Earlier question",str(self.agent.invoke.call_args))
        model.with_structured_output.reset_mock()
        for case in CASES:
            self.assertEqual(evaluate(case,False)["status"],"Needs review")
            prompt=self.agent.invoke.call_args.args[0]
            self.assertEqual(prompt[1].text,CASES[case][1])
            self.assertNotIn(CHECKS[case],str(prompt))
            self.assertEqual(len(prompt),5)
        model.with_structured_output.assert_not_called()

    def test_mixed_refund(self):
        rows = self.rows+[dict(line_no=3,unit_price="500",quantity=1,assembly_fee="0")]
        read.return_value=rows
        result=make_amount_tool("owner").invoke(dict(sources=["32"],order_id="Z",lines=[line(1,2,10),line(2)],new_fee=5))
        self.assertEqual(result["total"],"43.43")
        self.assertEqual(len(result["lines"]),2)

    def test_partial_credit(self):
        result=make_amount_tool("owner").invoke(dict(sources=["32"],order_id="Z",lines=[line(1,1,20),line(2)],include_delivery=True))
        self.assertEqual(result["total"],"29.08")
        self.assertEqual(result["delivery_credit"],"2.00")

    def test_price_floor_and_fee(self):
        tool=make_amount_tool("owner")
        self.assertEqual(tool.invoke(dict(sources=["32"],order_id="Z",lines=[line(2,difference=True)]))["total"],"0.00")
        for fee in [-1,float("inf"),float("nan")]:
            with self.assertRaises(ValueError):
                tool.invoke(dict(sources=["32"],order_id="Z",lines=[line()],new_fee=fee))

    def test_calendar_offsets(self):
        self.assertEqual(TODAY,date(2027,2,15))
        self.assertNotIn("date.today(",source(15))
        self.rows[0]["delivery_slot"]=TODAY+timedelta(days=2)
        tool=make_calendar_tool("owner")
        for offset in [-3,-2,1,0]:
            d=tool.invoke(dict(sources=["32"],order_id="Z",purpose="deadline", event="delivery_slot",days=offset))
            self.assertEqual(d["days_until_end"],2+offset)
            self.assertEqual(d["elapsed_days"],-2)


if __name__ == "__main__":
    unittest.main()
