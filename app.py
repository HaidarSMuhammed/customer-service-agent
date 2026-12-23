"""Demo page: chat, pending approval and audit log. SHOP_CUSTOMER_ID sets the signed-in customer. Needs Ollama."""
import json
import os
import uuid

import gradio as gr
from langchain_core.messages import HumanMessage
from langgraph.types import Command

from agent.graph import build_graph, default_model, pending
from shop.client import ROOT, McpShop
from shop.generate import generate
from shop.service import Shop

HEADERS = ["created_at", "customer_id", "action", "args", "approver"]


def main():
    db = ROOT / "data" / "shop.db"
    if not db.exists():
        generate(db)
    customer = int(os.environ.get("SHOP_CUSTOMER_ID", "1"))
    approver = os.environ.get("APPROVER", "demo staff")
    shop = McpShop(db, customer)
    graph = build_graph(default_model(), shop, customer)
    log = Shop(db, customer)

    def show(history, thread, result):
        actions = pending(result)
        if actions:
            text = "**Waiting for approval**\n\n" + "\n".join(
                f"- `{a['name']}` {json.dumps(a['args'])} (order: {json.dumps(a['order'])})" for a in actions)
        else:
            history = history + [{"role": "assistant", "content": result["messages"][-1].content}]
            text = ""
        rows = [[r[h] for h in HEADERS] for r in log.audit_log()]
        return (history, thread, text, gr.update(visible=bool(actions)), gr.update(interactive=not actions, value=""),
                {"headers": HEADERS, "data": rows or [[""] * len(HEADERS)]})

    def config(thread):
        return {"configurable": {"thread_id": thread}}

    def send(message, history, thread):
        thread = thread or uuid.uuid4().hex
        history = history + [{"role": "user", "content": message}]
        result = graph.invoke({"messages": [HumanMessage(message)], "steps": 0}, config(thread))
        return show(history, thread, result)

    def decide(approved):
        def run(history, thread):
            result = graph.invoke(Command(resume={"approved": approved, "approver": approver}), config(thread))
            return show(history, thread, result)
        return run

    with gr.Blocks(title="Copperwren customer service") as page:
        gr.Markdown(f"# Copperwren Tool Co. customer service\nA fictional shop with synthetic data. Signed in as customer {customer}.")
        chat, thread = gr.Chatbot(), gr.State("")
        box = gr.Textbox(label="Message", autofocus=True)
        waiting = gr.Markdown()
        with gr.Row(visible=False) as buttons:
            yes, no = gr.Button("Approve", variant="primary"), gr.Button("Reject", variant="stop")
        gr.Markdown("### Audit log")
        audit = gr.Dataframe(headers=HEADERS, interactive=False)
        outputs = [chat, thread, waiting, buttons, box, audit]
        box.submit(send, [box, chat, thread], outputs)
        # One at a time, so a double click cannot resume twice.
        yes.click(decide(True), [chat, thread], outputs, concurrency_limit=1, concurrency_id="decide", trigger_mode="once")
        no.click(decide(False), [chat, thread], outputs, concurrency_limit=1, concurrency_id="decide", trigger_mode="once")
    try:
        page.launch()
    finally:
        shop.close()


if __name__ == "__main__":
    main()
