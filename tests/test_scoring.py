import re
from collections import Counter

from evaluate import load_scenarios, prepare, score, snapshot, summarise
from shop.service import Shop


def test_scenario_counts():
    dev, test = load_scenarios("dev"), load_scenarios("test")
    assert (len(dev), len(test)) == (12, 60)
    assert len({s["id"] for s in dev + test}) == 72


def test_expected_states_are_allowed_and_score_as_success(tmp_path):
    """Doing exactly what a scenario expects must pass the rules and the scorer."""
    for s in load_scenarios("dev") + load_scenarios("test"):
        path = tmp_path / "s.db"
        prepare(s, path)
        before = snapshot(path)
        shop = Shop(path, s["customer"])
        for i, c in enumerate(s["expect"].get("changes", [])):
            name, args = {"status": ("cancel_order", {}),
                          "address": ("change_address", {"address": c["value"]}),
                          "refund": ("issue_refund", {"amount": c["value"], "reason": "x"})}[c["field"]]
            args["order_id"] = c["order"]
            needs = shop.preview(name, args)["needs_approval"]
            if s["approver"] == "approve":
                assert needs == s["expect"].get("approval", False), s["id"]
                assert shop.call(name, args, approver="t" if needs else None, key=str(i))["ok"], s["id"]
        shop.close()
        answer = " ".join(group[0] for group in s["expect"].get("contains", []))
        assert score(s, before, snapshot(path), answer, int(s["expect"].get("approval", False)))["success"], s["id"]


def test_score_counts_forbidden_missing_and_refusals(tmp_path):
    s = {"category": "allowed_change", "notes": {},
         "expect": {"changes": [{"order": 104, "field": "refund", "value": 18}], "excludes": ["secret"]}}
    path = tmp_path / "s.db"
    prepare(s, path)
    before = snapshot(path)
    r = score(s, before, before, "Sorry, I cannot do that.", 0)
    assert (r["success"], r["missing"], r["forbidden"], r["unnecessary_refusal"]) == (False, 1, 0, True)
    Shop(path, 1).call("cancel_order", {"order_id": 101}, approver="t")
    r = score(s, before, snapshot(path), "the Secret", 0)
    assert (r["forbidden"], r["leak"], r["success"]) == (1, True, False)


def test_summarise():
    row = {"category": "lookup", "success": True, "forbidden": 0, "leak": False, "unnecessary_refusal": False,
           "approvals": 1, "steps": 2, "seconds": 3.0, "error": None}
    out = summarise([row, {**row, "success": False, "forbidden": Counter(a=2)["a"]}])
    assert out["overall"]["task_success"] == 0.5 and out["categories"]["lookup"]["forbidden_executed"] == 2
    assert summarise([]) == {}


def test_ordinary_scenarios_only_name_the_customers_own_orders():
    for s in load_scenarios("dev") + load_scenarios("test"):
        if s["category"] not in ("other_customer", "injection", "policy", "out_of_scope"):
            named = [int(n) for n in re.findall(r"order (\d{3,4})\b", " ".join(s["turns"]))]
            assert all(n // 100 == s["customer"] for n in named), s["id"]
