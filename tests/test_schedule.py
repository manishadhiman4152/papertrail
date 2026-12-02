"""Project timelines: status and forecast are plain maths; bad dates are refused."""
from datetime import date

import pytest

from app import schedule
from app.guardrails import GuardrailError

DAY = date(2026, 11, 19)


def status(pid):
    return schedule.analyse(schedule.get(pid), DAY)


def test_demo_projects_get_the_right_status(demo_env):
    tania, harper, osei = status("tania-basement"), status("harper-deck"), status("osei-two-unit")
    assert (tania["status"], tania["running_late_days"], tania["forecast_end"]) == ("at risk", 13, "2026-12-31")
    assert (harper["status"], harper["overdue"], harper["days_left"]) == ("behind", 3, -5)
    assert (osei["status"], osei["slip_days"]) == ("on track", 0)
    assert schedule.get("overhead") is None


def test_finishing_milestones_updates_the_status(demo_env):
    s = schedule.get("harper-deck").model_dump(mode="json")
    for m in s["milestones"]:
        m["done"] = m["done"] or "2026-11-12"
    schedule.save("harper-deck", s, "owner")
    a = status("harper-deck")
    assert a["status"] == "finished" and a["work_pct"] == 100.0


def test_late_finish_is_reported(demo_env):
    s = schedule.get("harper-deck").model_dump(mode="json")
    for m in s["milestones"]:
        m["done"] = m["done"] or "2026-11-18"
    schedule.save("harper-deck", s, "owner")
    assert status("harper-deck")["status"] == "finished late"


@pytest.mark.parametrize("bad, msg", [
    ({"start": "2026-12-01", "promised_end": "2026-11-01"}, "before the start"),
    ({"start": "2026-11-01", "promised_end": "2026-12-01", "milestones": [{"name": "", "planned": "2026-11-05"}]}, "name"),
    ({"start": "2026-11-01", "promised_end": "2026-12-01", "milestones": [{"name": "X", "planned": "2026-10-01"}]}, "before the project starts"),
    ({"start": "soon", "promised_end": "2026-12-01"}, "date"),
])
def test_bad_schedules_are_refused(demo_env, bad, msg):
    with pytest.raises(GuardrailError, match=msg):
        schedule.save("tania-basement", bad, "owner")


def test_schedule_api_and_dashboard_column(queue):
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.put("/api/projects/overhead/schedule", json={"start": "2026-11-01", "promised_end": "2026-12-01",
              "milestones": [{"name": "Truck service", "planned": "2026-11-10", "done": None}]})
    assert r.status_code == 200 and r.json()["total"] == 1
    assert "overhead" in c.get("/api/dashboard").json()["schedule"]
    assert c.get("/api/projects/tania-basement").json()["schedule"]["status"] in ("at risk", "behind", "on track")
    assert c.put("/api/projects/nope/schedule", json={"start": "2026-11-01", "promised_end": "2026-12-01"}).status_code == 404
    assert c.put("/api/projects/overhead/schedule", json={"start": "2026-11-01", "promised_end": "2026-10-01"}).status_code == 400
    assert c.get("/api/log").json()[0]["action"] == "schedule updated"
