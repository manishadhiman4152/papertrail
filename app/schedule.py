"""
app/schedule.py - project timelines: start date, promised finish, milestones (Person 4, Manisha).

The owner enters these on the project page (Edit schedule). They are stored in
project_schedules.json next to the ledger. No AI: the progress and forecast below are plain maths.

    work done        = milestones finished / all milestones
    planned by today = milestones whose planned date has passed / all milestones
    time used        = days since start / days from start to the promised finish
    running late by  = the larger of: how late the last finished milestone was,
                       and how many days the next open milestone is overdue
    forecast finish  = promised finish + running late by     (the rest of the plan shifts by the delay)

Status:
    Finished  - every milestone done
    Behind    - a milestone is past its planned date and not done, or the promised date has passed
    At risk   - nothing overdue yet, but the forecast finish is after the promised date
    On track  - otherwise
"""

import json
import os
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field, field_validator, model_validator

from . import ledger
from .config import settings
from .guardrails import GuardrailError, clean_text


class Milestone(BaseModel):
    name: str
    planned: date
    done: date | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        v = clean_text(v, 120).strip()
        if not v:
            raise ValueError("every milestone needs a name")
        return v


class Schedule(BaseModel):
    start: date
    promised_end: date
    milestones: list[Milestone] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def _dates(self):
        if self.promised_end < self.start:
            raise ValueError("the promised finish is before the start")
        for m in self.milestones:
            if m.planned < self.start:
                raise ValueError(f"'{m.name}' is planned before the project starts")
        self.milestones.sort(key=lambda m: m.planned)
        return self


def today() -> date:
    """PAPERTRAIL_TODAY (Person 1's demo date setting) or the real date."""
    value = os.getenv("PAPERTRAIL_TODAY", "").strip()
    try:
        return date.fromisoformat(value) if value else date.today()
    except ValueError:
        return date.today()


def _path():
    return settings.base / "project_schedules.json"


def load_all() -> dict:
    p = _path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except ValueError:
        return {}


def get(project_id: str) -> Schedule | None:
    raw = load_all().get(project_id)
    if not raw:
        return None
    try:
        return Schedule.model_validate(raw)
    except ValueError:
        return None


def save(project_id: str, data: dict, by: str) -> Schedule:
    if project_id not in ledger.project_ids():
        raise KeyError(project_id)
    try:
        sched = Schedule.model_validate(data)
    except ValueError as e:
        msg = e.errors()[0]["msg"] if hasattr(e, "errors") else str(e)
        raise GuardrailError(f"Schedule not saved: {msg.replace('Value error, ', '')}")
    allsched = load_all()
    allsched[project_id] = sched.model_dump(mode="json")
    _path().parent.mkdir(parents=True, exist_ok=True)
    _path().write_text(json.dumps(allsched, indent=2), encoding="utf-8")
    ledger.log("schedule updated", {"project": project_id, "start": str(sched.start),
                                    "promised_end": str(sched.promised_end),
                                    "milestones": len(sched.milestones),
                                    "done": sum(1 for m in sched.milestones if m.done), "by": by})
    return sched


def analyse(sched: Schedule | None, on: date | None = None) -> dict | None:
    """Progress, forecast and status for one schedule."""
    if sched is None:
        return None
    t = on or today()
    total = len(sched.milestones)
    done = [m for m in sched.milestones if m.done]
    span = max((sched.promised_end - sched.start).days, 1)
    elapsed = max((min(t, sched.promised_end + timedelta(days=3650)) - sched.start).days, 0)
    time_pct = round(min(elapsed / span * 100, 999), 1)
    work_pct = round(len(done) / total * 100, 1) if total else None

    rows = []
    for m in sched.milestones:
        if m.done:
            late = (m.done - m.planned).days
            state = "done late" if late > 0 else "done on time"
        elif m.planned < t:
            late = (t - m.planned).days
            state = "overdue"
        else:
            late = 0
            state = "upcoming"
        rows.append({"name": m.name, "planned": m.planned.isoformat(),
                     "done": m.done.isoformat() if m.done else None, "state": state, "days_late": late})

    finished = total > 0 and len(done) == total
    overdue = [r for r in rows if r["state"] == "overdue"]
    last_done = next((r for r in reversed(rows) if r["done"]), None)
    delay = max(last_done["days_late"] if last_done else 0,
                overdue[0]["days_late"] if overdue else 0, 0)
    if finished:
        forecast = max(m.done for m in done)
    elif total:
        forecast = max(sched.promised_end + timedelta(days=delay), t)
    else:
        forecast = None
    slip = (forecast - sched.promised_end).days if forecast else None
    planned_by_today = sum(1 for m in sched.milestones if m.planned <= t)

    if finished:
        status = "finished" if forecast <= sched.promised_end else "finished late"
    elif overdue or t > sched.promised_end:
        status = "behind"
    elif slip is not None and slip > 0:
        status = "at risk"
    else:
        status = "on track"

    nxt = next((r for r in rows if r["state"] in ("upcoming", "overdue")), None)
    return {
        "start": sched.start.isoformat(), "promised_end": sched.promised_end.isoformat(),
        "today": t.isoformat(), "milestones": rows, "total": total, "done": len(done),
        "work_pct": work_pct, "time_pct": time_pct, "planned_by_today": planned_by_today,
        "running_late_days": delay,
        "forecast_end": forecast.isoformat() if forecast else None, "slip_days": slip,
        "days_left": (sched.promised_end - t).days, "overdue": len(overdue),
        "late_done": sum(1 for r in rows if r["state"] == "done late"),
        "next": nxt, "status": status,
    }


def overview() -> dict:
    """Status per project for the main Dashboard table."""
    out = {}
    for pid in ledger.project_ids():
        a = analyse(get(pid))
        if a:
            out[pid] = {"status": a["status"], "promised_end": a["promised_end"],
                        "work_pct": a["work_pct"], "time_pct": a["time_pct"]}
    return out
