from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

HIGH_RISK = {"PLC-07", "HMI-02"}
ASSETS = {
    "PLC-03": {"name": "Filter backwash", "risk": "medium"},
    "PLC-05": {"name": "Intake pumps", "risk": "medium"},
    "PLC-07": {"name": "Chlorine dosing", "risk": "high"},
    "HMI-02": {"name": "Operator screen", "risk": "high"},
}
VENDORS = {"Karan": "Aquilon Pumps", "Meera": "Brightline Controls"}
SUPERVISORS = {"Asha", "Joel"}

def parse_time(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timestamps must include a timezone.")
    return dt.astimezone(timezone.utc)

@dataclass
class Decision:
    allow: bool
    reason: str

def decide(request: dict, approver: str, now: datetime,
           prior_approvals: Optional[set] = None) -> Decision:
    """Pure approval policy function. High-risk grants require two distinct supervisors."""
    prior_approvals = prior_approvals or set()
    if approver not in SUPERVISORS:
        return Decision(False, "Only a supervisor may approve.")
    if approver == request.get("vendor"):
        return Decision(False, "A requester cannot approve their own request.")
    if request.get("status") != "pending":
        return Decision(False, "Request is not pending.")
    try:
        start = parse_time(request["start_at"])
        end = parse_time(request["end_at"])
    except (KeyError, ValueError, TypeError):
        return Decision(False, "Invalid or timezone-naive access window.")
    now = now.astimezone(timezone.utc)
    if not (start < end and now < end):
        return Decision(False, "The requested access window is invalid or has already ended.")
    if request.get("asset_id") in HIGH_RISK and approver in prior_approvals:
        return Decision(False, "A supervisor may approve only once.")
    return Decision(True, "Approval accepted.")
