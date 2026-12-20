"""Offline tests for notebook functions. Requires pydantic 2 and pypdf."""
import ast
import json
import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from pypdf import PdfReader

TODAY = date(2030, 3, 1)
cells = json.loads(Path("2-ferncastle-chatbot.ipynb").read_text("utf8"))["cells"]
for cell in cells:
    if cell["cell_type"] != "code":
        continue
    code = "".join(cell["source"])
    if code.startswith("%"):
        continue
    tree = ast.parse(code)
    if "class Selection(" in code:
        exec(code)
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name == "ground_terms":
            exec(ast.get_source_segment(code, fn))

pdf = PdfReader("data/Ferncastle_Home_Policy.pdf")
text = "\n".join(page.extract_text() for page in pdf.pages)
pieces = re.split(r"(?m)^(\d+\.\d+) ", text)
sources = dict(zip(pieces[1::2], pieces[2::2]))


def row(age=5, **kwargs):
    return dict(dict(order_id="X", sku="AX", name="Desk", category="tables",
                     quantity=2, unit_price="125", delivery_fee="12", assembly_fee="0",
                     delivery_method="white_glove", status="delivered", note_topic="none",
                     delivered_date=(TODAY-timedelta(days=age)).isoformat(),
                     order_date="2030-02-21", current_price="100", made_to_order=False,
                     clearance=False, club_member=False), **kwargs)


def answer(rows, action="return", scope="selected", index=0, policy=sources):
    choice = Selection(row=index, action=action, days=0, rate=0, reason="")
    plan = Decision(scope=scope, selections=[choice], credit_delivery=True, pickup=0,
                    damage_days=0, guidance="", sections=[])
    return render_plan(ground_terms(plan, rows, policy), rows, policy)


def check():
    assert "Refund: $133.50" in answer([row(30)])
    assert "unavailable" in answer([row(31)])
    assert "Refund: $171.00" in answer([row(club_member=True)])
    assert "Refund: $250.00" in answer([row(category="lighting", delivery_method="parcel")])
    assert "Refund:" not in answer([row(clearance=True)])
    assert "Refund:" not in answer([row(made_to_order=True)])
    rows = [row(order_id="Y"), row(), row(sku="AB"), row(clearance=True)]
    whole = answer(rows, scope="whole_order", index=1)
    assert "Y ·" not in whole and "Refund: $346.00" in whole and "excluded" in whole
    assert "Y ·" not in answer(rows, index=1)
    assert answer(rows, "price_match", "repeat_purchases").count("price match deadline") == 3
    book = row(delivery_slot="2030-03-03", delivered_date=None, status="processing")
    assert "March 03, 2030" in answer([book], "delivery")
    assert "Assembly" not in answer([book], "delivery")
    assert "Assembly" in answer([dict(book, assembly_fee="25")], "delivery")
    assert "Refund:" not in answer([row(12, category="mattresses")])
    assert "exchange" not in answer([row(104, category="mattresses")])
    changed = dict(sources)
    changed["5.1"] = changed["5.1"].replace("15%", "20%")
    changed["5.4"] = changed["5.4"].replace("$79", "$40")
    assert "Refund: $160.00" in answer([row()], policy=changed)
    sofa = answer([row(category="sofas", made_to_order=True)])
    assert "10 years" in sofa and "2 years" in sofa and "Section 7.1" in sofa
    assert "5 years" not in sofa
    assert "Upholstery" not in answer([row(category="tables", clearance=True)])
    assert "Electrical parts" in answer([row(category="lighting", clearance=True)])
    assert warranty_terms("sofas", {}) == ""
    assert "13 years" in warranty_terms("sofas", {"7.1": sources["7.1"].replace("10 years", "13 years")})
    purchases = [row(order_id="Old", order_date="2030-01-01"),
                 row(order_id="New", quantity=3), row(order_id="Different", sku="BX")]
    comparison = answer(purchases, "price_match", index=1)
    assert "Old" in comparison and "expired" in comparison
    assert "New" in comparison and "$75.00" in comparison
    assert "Different" not in comparison
    limited = answer(purchases, "price_match", "restricted_purchase", index=1)
    assert "Old" not in limited and "New" in limited
    assert "no lower current price" in answer([row(current_price="145")], "price_match")
    print("26 offline assertions passed")


if __name__ == "__main__":
    check()
