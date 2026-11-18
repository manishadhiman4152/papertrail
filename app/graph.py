"""
app/graph.py - LangGraph orchestration with a human-in-the-loop pause (Person 4).

Every review card runs through the same small graph, one LangGraph "thread" per card:

    prepare  ->  human_review  ->  commit  ->  END
                    ^   |              |
                    |___| (rule broken) |
                    |__________________| (commit refused, e.g. duplicate)

* prepare      : guardrail checks on the card (instructions hidden in text, duplicates).
* human_review : interrupt() - the graph STOPS here and is saved in SQLite. It only continues when
                 the web app resumes it with the human's click (Command(resume=decision)).
* commit       : runs the ONE action the human chose, from the allowlist in app/actions.py.

Because the pause is saved in a SQLite checkpoint, waiting cards survive a server restart.
"""

import sqlite3
import threading
from typing import TypedDict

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
    raw = interrupt({"item_id": item.id, "kind": item.kind,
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


def build_graph(checkpointer):
    g = StateGraph(ReviewState)
    g.add_node("prepare", prepare)
    g.add_node("human_review", human_review)
    g.add_node("commit", commit)
    g.add_edge(START, "prepare")
    g.add_edge("prepare", "human_review")
    g.add_conditional_edges("human_review", after_review, ["human_review", "commit"])
    g.add_conditional_edges("commit", after_commit, ["human_review", END])
    return g.compile(checkpointer=checkpointer)


# ---- one shared graph per process ------------------------------------------------------

class ReviewGraph:
    def __init__(self, db_path):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.graph = build_graph(SqliteSaver(self._conn))

    @staticmethod
    def _cfg(item_id: str) -> dict:
        return {"configurable": {"thread_id": item_id}}

    def start(self, item: ReviewItem) -> dict:
        """Run a new card up to the pause. Returns the card as it waits (with any new flags)."""
        with self._lock:
            self.graph.invoke({"item": item.model_dump(mode="json")}, self._cfg(item.id))
            return self.graph.get_state(self._cfg(item.id)).values

    def is_waiting(self, item_id: str) -> bool:
        snap = self.graph.get_state(self._cfg(item_id))
        return bool(snap.next) and "human_review" in snap.next

    def resume(self, item_id: str, decision: dict) -> dict:
        """Resume a paused card with the human's click. Returns the new state values."""
        with self._lock:
            if not self.is_waiting(item_id):
                raise GuardrailError("This card is not waiting for a decision")
            self.graph.invoke(Command(resume=decision), self._cfg(item_id))
            return self.graph.get_state(self._cfg(item_id)).values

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
