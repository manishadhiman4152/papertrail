"""
app/graph.py - LangGraph orchestration with a human-in-the-loop pause (Person 4, Manisha).

The REVIEW SUBGRAPH runs for every card:

    prepare  ->  human_review  ->  commit  ->  done
                    ^   |              |
                    |___| (rule broken) |
                    |__________________| (commit refused, e.g. duplicate)

* prepare      : guardrail checks on the card (instructions hidden in text, duplicates).
* human_review : interrupt() - the graph STOPS here and is saved in SQLite. It only continues when
                 the web app resumes it with the human's click (Command(resume=...)).
* commit       : runs the ONE action the human chose, from the allowlist in app/actions.py.

It is used inside two parent graphs, both saved in the same SQLite checkpoint file:

  * the EMAIL graph (app/agent_graph.py): one run per email, from the email agent's
    reasoning loop all the way to the human review of every card it made - one graph end to end.
  * the CARD graph (below): one run per card that did not come from the email graph
    (Person 1/2 output files, uploads, payments).

Several cards of one email wait at the same time; each click resumes only its own card.
Because the pauses are saved, waiting cards survive a server restart.
"""

import operator
import sqlite3
import threading
from typing import Annotated, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import actions, ledger
from .config import settings
from .guardrails import ALLOWED_ACTIONS, GuardrailError, check_decision, scan_item
from .models import ReviewItem


class ReviewState(TypedDict, total=False):
    item: dict
    decision: dict | None
    error: str | None
    status: str
    outcome: dict | None


# ---- nodes -----------------------------------------------------------------------------

def prepare(state: ReviewState) -> dict:
    item = ReviewItem.model_validate(state["item"])
    flags = list(item.flags)
    for f in scan_item(item):
        if f not in flags:
            flags.append(f)
    if item.kind == "receipt":
        r = item.payload.get("receipt") or {}
        dup = ledger.find_duplicate_expense(item.id, r.get("supplier"), r.get("invoice_number"))
        if dup:
            flags.append(f"Possible duplicate: {dup}")
    item = item.model_copy(update={"flags": flags})
    return {"item": item.model_dump(mode="json"), "status": "pending", "error": None}


def human_review(state: ReviewState) -> dict:
    item = ReviewItem.model_validate(state["item"])
    # ---- the pause: nothing below runs until a human clicks ----
    raw = interrupt({"item_id": item.id, "kind": item.kind, "item": item.model_dump(mode="json"),
                     "error": state.get("error"),
                     "allowed_actions": sorted(ALLOWED_ACTIONS[item.kind]),
                     "message": "Waiting for a human decision"})
    try:
        decision = check_decision(item, raw, ledger.project_ids())
    except GuardrailError as e:
        return {"decision": None, "error": str(e)}
    return {"decision": decision.model_dump(), "error": None}


def commit(state: ReviewState) -> dict:
    from .models import Decision
    item = ReviewItem.model_validate(state["item"])
    decision = Decision.model_validate(state["decision"])
    try:
        status, outcome = actions.run(item, decision)
    except (GuardrailError, ledger.LedgerError) as e:
        return {"error": str(e), "decision": None}
    item = item.model_copy(update={"status": status, "outcome": outcome})
    return {"item": item.model_dump(mode="json"), "status": status, "outcome": outcome, "error": None}


def after_review(state: ReviewState) -> str:
    return "human_review" if state.get("error") else "commit"


def after_commit(state: ReviewState) -> str:
    return "human_review" if state.get("error") else END


def build_review_subgraph():
    g = StateGraph(ReviewState)
    g.add_node("prepare", prepare)
    g.add_node("human_review", human_review)
    g.add_node("commit", commit)
    g.add_edge(START, "prepare")
    g.add_edge("prepare", "human_review")
    g.add_conditional_edges("human_review", after_review, ["human_review", "commit"])
    g.add_conditional_edges("commit", after_commit, ["human_review", END])
    return g.compile()          # no checkpointer of its own: it is saved inside its parent graph


REVIEW = build_review_subgraph()


def review_node(state: dict) -> dict:
    """Parent-graph node: one card through the review subgraph. Several run side by side."""
    out = REVIEW.invoke({"item": state["item"]})
    return {"reviews": [out["item"]]}


class CardState(TypedDict, total=False):
    item: dict
    reviews: Annotated[list, operator.add]


def build_card_graph(checkpointer):
    g = StateGraph(CardState)
    g.add_node("review", review_node)
    g.add_edge(START, "review")
    g.add_edge("review", END)
    return g.compile(checkpointer=checkpointer)


# ---- one manager for every paused card -------------------------------------------------

class ReviewGraph:
    """Finds the paused card in whichever graph run it lives (email run or card run)."""

    def __init__(self, db_path):
        from .agent_graph import build_email_graph
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        saver = SqliteSaver(self._conn)
        self.cards = build_card_graph(saver)
        self.emails = build_email_graph(saver)
        self._conn.execute("CREATE TABLE IF NOT EXISTS card_threads (item_id TEXT PRIMARY KEY, thread_id TEXT)")
        self._conn.commit()

    @staticmethod
    def _cfg(thread_id: str, **extra) -> dict:
        return {"configurable": {"thread_id": thread_id, **extra}}

    def _remember(self, item_id: str, thread_id: str):
        self._conn.execute("INSERT OR REPLACE INTO card_threads VALUES (?, ?)", (item_id, thread_id))
        self._conn.commit()

    def _thread(self, item_id: str) -> str:
        row = self._conn.execute("SELECT thread_id FROM card_threads WHERE item_id=?", (item_id,)).fetchone()
        return row[0] if row else f"card:{item_id}"

    def _graph(self, thread_id: str):
        return self.emails if thread_id.startswith("email:") else self.cards

    def _interrupt(self, item_id: str):
        tid = self._thread(item_id)
        graph = self._graph(tid)
        snap = graph.get_state(self._cfg(tid))
        hit = next((i for i in snap.interrupts if (i.value or {}).get("item_id") == item_id), None)
        return graph, tid, snap, hit

    def _view(self, item_id: str) -> dict:
        graph, tid, snap, hit = self._interrupt(item_id)
        if hit:
            return {"item": hit.value["item"], "error": hit.value.get("error")}
        done = next((r for r in snap.values.get("reviews") or [] if r.get("id") == item_id), None)
        return {"item": done, "error": None}

    def start(self, item: ReviewItem) -> dict:
        """Run a new card (not from the email graph) up to the pause."""
        with self._lock:
            tid = f"card:{item.id}"
            self._remember(item.id, tid)
            self.cards.invoke({"item": item.model_dump(mode="json")}, self._cfg(tid))
            return self._view(item.id)

    def run_email(self, email: dict) -> list[dict]:
        """The whole flow for one email, in ONE graph run, up to the human-review pauses.
        Returns the waiting cards (with their guardrail flags)."""
        with self._lock:
            tid = f"email:{email['id']}"
            cfg = self._cfg(tid)
            if self.emails.get_state(cfg).values:
                raise GuardrailError(f"Email {email['id']} was already processed")
            self.emails.invoke({"email": email}, cfg)
            snap = self.emails.get_state(cfg)
            waiting = [i.value["item"] for i in snap.interrupts]
            for card in waiting:
                self._remember(card["id"], tid)
            return waiting

    def email_result(self, email_id: str) -> dict:
        return self.emails.get_state(self._cfg(f"email:{email_id}")).values

    def is_waiting(self, item_id: str) -> bool:
        return self._interrupt(item_id)[3] is not None

    def resume(self, item_id: str, decision: dict) -> dict:
        """Resume ONE paused card with the human's click. Other cards keep waiting."""
        with self._lock:
            graph, tid, snap, hit = self._interrupt(item_id)
            if hit is None:
                raise GuardrailError("This card is not waiting for a decision")
            graph.invoke(Command(resume={hit.id: decision}), self._cfg(tid))
            return self._view(item_id)

    def close(self):
        self._conn.close()


_graph: ReviewGraph | None = None


def get_graph() -> ReviewGraph:
    global _graph
    if _graph is None:
        settings.state_dir.mkdir(parents=True, exist_ok=True)
        _graph = ReviewGraph(settings.state_dir / "checkpoints.db")
    return _graph


def reset_graph():
    global _graph
    if _graph is not None:
        _graph.close()
    _graph = None
