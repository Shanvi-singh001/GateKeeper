from datetime import datetime, timezone, timedelta
from app.domain import decide

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
def req(**kw):
    base = {"vendor":"Karan","asset_id":"PLC-03","reason":"Filter maintenance",
            "start_at":(NOW+timedelta(minutes=1)).isoformat(),
            "end_at":(NOW+timedelta(minutes=61)).isoformat(),"status":"pending"}
    base.update(kw); return base

def test_supervisor_can_approve_medium():
    assert decide(req(), "Asha", NOW).allow

def test_vendor_cannot_approve():
    assert not decide(req(), "Karan", NOW).allow

def test_unknown_actor_cannot_approve():
    assert not decide(req(), "Admin", NOW).allow

def test_pending_required():
    assert not decide(req(status="rejected"), "Asha", NOW).allow

def test_high_risk_second_supervisor_must_be_distinct():
    r=req(asset_id="PLC-07")
    assert decide(r,"Asha",NOW).allow
    assert not decide(r,"Asha",NOW,{"Asha"}).allow
    assert decide(r,"Joel",NOW,{"Asha"}).allow

def test_approval_outside_window_denied():
    r=req(start_at=(NOW-timedelta(minutes=5)).isoformat(),end_at=(NOW-timedelta(minutes=1)).isoformat())
    assert not decide(r,"Asha",NOW).allow

def test_timezone_required():
    assert not decide(req(start_at="2026-11-20T13:00:00",end_at="2026-11-20T14:00:00"),"Asha",NOW).allow
