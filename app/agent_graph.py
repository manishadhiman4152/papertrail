"""
app/agent_graph.py - the whole flow for one email as ONE LangGraph graph (Person 4, Manisha).

    START
      -> agent  <->  tools          Person 1's email agent: the model thinks, calls a tool, reads
                                    the result, thinks again ... (at most 8 model calls)
      -> finish                     Person 1's code rules on the result (suspicious emails, look-alike
                                    senders, the overhead rule, "never guess a project")
      -> draft_replies              Person 1's reply drafts for client messages (amounts filled by code)
      -> read_documents             Person 2: page images -> receipt read by the vision model ->
                                    amount checks -> project match (memory first, then keywords)
      -> make_cards                 the review cards
      -> review  (one per card, side by side, via Send)
             prepare -> human_review [interrupt: PAUSE] -> commit     (app/graph.py)
      -> END

Nothing here is new AI logic: the prompt, the tools and the safety rules are Person 1's, the
receipt reading and matching are Person 2's, the review and commit are the same as everywhere in
the app. What is new is that it all runs as one graph with one saved state per email, so a
teacher can follow an email from the agent's first thought to the human's click and the sheet row.

The model comes from Person 1's get_client_and_model() (.env). Tests set LLM_OVERRIDE to a fake one.
The client is looked up at run time, never saved in the graph's checkpoint.
"""

import json
import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from schemas import EmailItem

from . import adapters
from .config import settings
from .graph import review_node

MAX_MODEL_CALLS = 8     # same limit as Person 1's triage_agent()


class EmailState(TypedDict, total=False):
    email: dict
    messages: list
    model_calls: int
    steps: list
    actions: list
    final: dict | None
    filtered: bool
    result: dict
    drafts: list
    receipt_records: list
    cards: list
    reviews: Annotated[list, operator.add]


LLM_OVERRIDE = None     # (client, model) - tests only


def _llm(config=None):
    if LLM_OVERRIDE is not None:
        return LLM_OVERRIDE
    from triage import get_client_and_model     # Person 1: Azure / OpenAI client from .env
    return get_client_and_model()


def _ctx(state):
    """Person 1's ToolContext, rebuilt from the saved state (the graph state is the memory)."""
    from tools import ToolContext
    ctx = ToolContext(EmailItem(**state["email"]))
    ctx.steps = list(state.get("steps") or [])
    ctx.actions = list(state.get("actions") or [])
    ctx.final = state.get("final")
    ctx.finished = ctx.final is not None
    return ctx


# ---- the agent: reasoning loop --------------------------------------------------------

def agent(state: EmailState, config) -> dict:
    from tools import TOOL_SPECS
    from triage import AGENT_PROMPT, blocked_by_content_filter, email_as_text
    email = EmailItem(**state["email"])
    messages = list(state.get("messages") or [
        {"role": "system", "content": AGENT_PROMPT},
        {"role": "user", "content": email_as_text(email)}])      # email wrapped as untrusted data
    client, model = _llm(config)
    try:
        resp = client.chat.completions.create(model=model, messages=messages, tools=TOOL_SPECS,
                                              tool_choice="auto")
    except Exception as e:
        if blocked_by_content_filter(e):
            return {"filtered": True, "messages": messages}
        raise
    msg = resp.choices[0].message
    if not msg.tool_calls:
        messages += [{"role": "assistant", "content": msg.content or ""},
                     {"role": "user", "content": "Please finish by calling submit_triage."}]
    else:
        messages.append({"role": "assistant", "content": msg.content,
                         "tool_calls": [tc.model_dump() for tc in msg.tool_calls]})
    return {"messages": messages, "model_calls": (state.get("model_calls") or 0) + 1}


def tools(state: EmailState) -> dict:
    """Run the tools the model asked for. Person 1's ToolContext refuses anything not on its list."""
    ctx = _ctx(state)
    messages = list(state["messages"])
    for tc in messages[-1].get("tool_calls") or []:
        result = ctx.call(tc["function"]["name"], tc["function"]["arguments"])
        messages.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(result)})
    return {"messages": messages, "steps": ctx.steps, "actions": ctx.actions, "final": ctx.final}


def after_agent(state: EmailState) -> str:
    if state.get("filtered"):
        return "finish"
    if state["messages"][-1].get("tool_calls"):
        return "tools"
    return "finish" if state["model_calls"] >= MAX_MODEL_CALLS else "agent"


def after_tools(state: EmailState) -> str:
    if state.get("final") is not None or state["model_calls"] >= MAX_MODEL_CALLS:
        return "finish"
    return "agent"


def finish(state: EmailState) -> dict:
    """Person 1's code rules on what the agent decided (defence in depth, no AI)."""
    from triage import _agent_result, filtered_result
    email = EmailItem(**state["email"])
    if state.get("filtered"):
        result = filtered_result(email, "agent")
    else:
        result = _agent_result(email, _ctx(state), [])
    return {"result": result.model_dump(mode="json")}


# ---- after the agent: drafts, documents, cards ----------------------------------------

def draft_replies(state: EmailState, config) -> dict:
    """Person 1: the AI writes the words, code checks them and fills the amounts."""
    r = state["result"]
    if r["category"] == "new_enquiry":                 # a lead: a reply that offers a visit, never a price
        from .enquiry import write_reply
        card = next((a for a in r.get("actions") or [] if a.get("type") == "enquiry_card"), {})
        try:
            llm = _llm(config)
        except Exception:
            llm = None
        return {"drafts": [write_reply(state["email"], card, llm)]}
    if r["category"] != "client_message" or r.get("project_status") != "linked":
        return {"drafts": []}
    from reply_drafts import check_and_fill, write_draft
    email = EmailItem(**state["email"])
    client, model = _llm(config)
    try:
        ai = write_draft(email, client, model)
        body, values, flags = check_and_fill(ai["template"], r["project_id"], email.sender_email)
        draft = {"email_id": email.id, "project": r["project_id"], "to": email.sender_email,
                 "subject": ai["subject"], "body": body, "filled_by_code": values, "flags": flags,
                 "status": "check before sending" if flags else "ready for human review"}
    except Exception as e:
        draft = {"email_id": email.id, "project": r["project_id"], "to": email.sender_email,
                 "subject": f"Re: {email.subject}", "body": "", "filled_by_code": {},
                 "flags": [f"The reply could not be written ({type(e).__name__}) - write it yourself"],
                 "status": "check before sending"}
    return {"drafts": [draft]}


def read_documents(state: EmailState) -> dict:
    """Person 2 for every attachment the agent handed to the pipeline."""
    from pdf_to_images import to_images
    from project_matching import match_project
    from . import service
    email = state["email"]
    records = []
    for a in state["result"].get("actions") or []:
        if a.get("type") != "pipeline":
            continue
        filename = a["filename"]
        record = {"email_id": email["id"], "source_file": filename, "review_status": "pending",
                  "extraction_method": "vision_model"}
        src = adapters.find_attachment(email["id"], filename)
        images = []
        if src is None:
            record["error"] = "attachment file not found"
        else:
            record["source_path"] = adapters.rel(src)
            try:
                images = to_images(src, settings.uploads_dir / email["id"] / "pages")
            except Exception as e:
                record["error"] = f"could not read the file ({e})"
        record["images"] = [adapters.rel(p) for p in images]
        receipt, err = (service._extract(images[0]) if images else (None, record.get("error")))
        record["receipt"] = receipt.model_dump(mode="json") if receipt is not None else None
        record["processing_status"] = "ok" if receipt is not None else "error"
        if err:
            record["error"] = err
        record["warnings"] = [f"The file has {len(images)} pages; only page 1 was read - check the rest"] \
            if len(images) > 1 else []
        record["project_match"] = match_project(f"{email['subject']}\n{email['body']}")
        records.append(record)
    return {"receipt_records": records}


def make_cards(state: EmailState) -> dict:
    r = state["result"]
    email = state["email"]
    queue = [{**a, "summary": a.get("summary") or r.get("summary")} for a in r.get("actions") or []
             if a.get("type") in ("quote_card", "email_card", "enquiry_card", "flag", "ask_project")]
    emails = {email["id"]: email}
    cards = adapters.cards_from_person1(queue, state.get("drafts") or [], [r], emails)
    cards += [adapters.receipt_card(rec, emails, {}) for rec in state.get("receipt_records") or []]
    return {"cards": [c.model_dump(mode="json") for c in cards]}


def to_review(state: EmailState):
    """Fan out: every card goes to its own review, side by side (LangGraph Send)."""
    return [Send("review", {"item": c}) for c in state.get("cards") or []] or END


def build_email_graph(checkpointer):
    g = StateGraph(EmailState)
    g.add_node("agent", agent)
    g.add_node("tools", tools)
    g.add_node("finish", finish)
    g.add_node("draft_replies", draft_replies)
    g.add_node("read_documents", read_documents)
    g.add_node("make_cards", make_cards)
    g.add_node("review", review_node)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", after_agent, ["tools", "agent", "finish"])
    g.add_conditional_edges("tools", after_tools, ["agent", "finish"])
    g.add_edge("finish", "draft_replies")
    g.add_edge("draft_replies", "read_documents")
    g.add_edge("read_documents", "make_cards")
    g.add_conditional_edges("make_cards", to_review, ["review", END])
    g.add_edge("review", END)
    return g.compile(checkpointer=checkpointer)


def mermaid() -> str:
    """The graph as a Mermaid diagram (for the README / slides)."""
    return build_email_graph(None).get_graph(xray=True).draw_mermaid()
