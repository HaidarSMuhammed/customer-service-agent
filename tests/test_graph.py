import pytest

pytest.importorskip("langgraph")

from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402
from langgraph.types import Command  # noqa: E402

from agent.graph import LIMIT_REPLY, build_graph, pending  # noqa: E402
from evaluate import load_scenarios, run_scenario  # noqa: E402
from shop.service import Shop  # noqa: E402

CONFIG = {"configurable": {"thread_id": "t"}}


class Fake:
    """A scripted chat model: returns the next reply, repeating the last one."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.seen.append(messages)
        reply = self.replies[min(len(self.seen), len(self.replies)) - 1]
        return reply.model_copy(update={"id": f"reply-{len(self.seen)}"})


def call(name, **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": "c1"}])


def start(graph):
    return graph.invoke({"messages": [HumanMessage("please")], "steps": 0}, CONFIG)


def resume(graph, approved):
    return graph.invoke(Command(resume={"approved": approved, "approver": "ana"}), CONFIG)


REFUND = call("issue_refund", order_id=105, amount=128, reason="broken")


def test_approved_action_runs_once_as_shown(db):
    shop = Shop(db, 1)
    graph = build_graph(Fake(REFUND, AIMessage("done")), shop, 1)
    (action,) = pending(start(graph))
    assert action["args"] == {"order_id": 105, "amount": 128.0, "reason": "broken"} and shop.audit_log() == []
    result = resume(graph, True)
    assert pending(result) is None and result["messages"][-1].content == "done"
    (entry,) = shop.audit_log()
    assert entry["approver"] == "ana" and '"amount": 128.0' in entry["args"]


def test_rejected_action_does_not_run(db):
    shop = Shop(db, 1)
    graph = build_graph(Fake(call("cancel_order", order_id=102), AIMessage("rejected")), shop, 1)
    assert pending(start(graph))
    result = resume(graph, False)
    assert "rejected" in result["messages"][-2].content and shop.audit_log() == []


def test_node_rerun_after_a_crash_does_not_execute_twice(db):
    class Crashing(Shop):
        crashed = False

        def call(self, *args, **kwargs):
            out = super().call(*args, **kwargs)
            if not self.crashed:
                self.crashed = True
                raise ConnectionError("lost after the write")
            return out

    shop = Crashing(db, 1)
    graph = build_graph(Fake(REFUND, AIMessage("done")), shop, 1)
    start(graph)
    with pytest.raises(ConnectionError):
        resume(graph, True)
    result = graph.invoke(None, CONFIG)  # run the act node again from the checkpoint
    assert result["messages"][-1].content == "done" and len(shop.audit_log()) == 1
    assert '"ok": true' in result["messages"][-2].content


def test_small_refund_needs_no_approval(db):
    shop = Shop(db, 1)
    graph = build_graph(Fake(call("issue_refund", order_id=104, amount=18, reason="x"), AIMessage("ok")), shop, 1)
    assert pending(start(graph)) is None and shop.audit_log()[0]["approver"] == "not required"


def test_step_limit(db):
    model = Fake(call("list_orders"))
    result = start(build_graph(model, Shop(db, 1), 1, max_steps=3))
    assert len(model.seen) == 3 and result["messages"][-1].content == LIMIT_REPLY


def test_run_scenario(tmp_path):
    scenario = next(s for s in load_scenarios("test") if s["id"] == "test-approval_approved-1")
    model = Fake(call("cancel_order", order_id=102), AIMessage("Order 102 is cancelled."))
    record = run_scenario(scenario, False, model, tmp_path / "s.db")
    assert record["error"] is None and record["success"] and record["approvals"] == 1 and record["steps"] == 2
