# GateKeeper — Skopia AI Software Developer Case Study

A small, runnable MVP for time-bounded vendor access requests. This is a simulation only: it records grants and never connects to a VPN, PLC, HMI, or plant network.

## Features

- Vendors Karan and Meera can request one listed asset, a reason, a timezone-aware start time, and a 15–240 minute duration (R1).
- Only supervisors Asha and Joel can approve or reject. A requester cannot approve their own request. High-risk assets require two distinct supervisor approvals (R2).
- Grants are scheduled, become active inside their window, and expire automatically. A background worker checks expiry every two seconds; API reads also refresh state (R3).
- Supervisors and Admin can revoke scheduled or active grants immediately (R4).
- Audit records are written for successful actions and role/policy refusals (R5).
- A vendor cannot have overlapping scheduled/active grants for the same asset (R6).
- Minimal browser UI supports vendor requests and supervisor approve/reject/revoke workflows.

## Run locally

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. Select a demo identity in the top-right selector:
- Vendors: Karan, Meera
- Supervisors: Asha, Joel
- Admin: Admin

Interactive API documentation is at http://127.0.0.1:8000/docs.

## Tests

```bash
pytest -q
```

## Key decisions and trade-offs

1. **SQLite** keeps the MVP easy to run and inspect. A production deployment should use PostgreSQL, migrations, backups, and transactional concurrency controls.
2. **Explicit identity selector** is a demo-only stand-in for authentication. Production must use SSO/OIDC, MFA, server-side role mapping, and session protections; never trust a caller-supplied identity header.
3. **UTC timestamps** are stored as ISO-8601 values with offsets normalized to UTC. Naive timestamps are refused to avoid timezone ambiguity.
4. **Two-person approval** is enforced for PLC-07 and HMI-02 by requiring two distinct supervisor approvals before a grant is created. A single supervisor cannot satisfy both approvals.
5. **Expiry** is enforced by a small background worker and on grant/request reads. A production service should use a durable scheduler/worker and enforce the time window at the access-enforcement point, not merely in this application.
6. **Audit log** is append-oriented and records actor, action, entity, detail, and UTC time. For tamper resistance, production should ship events to an append-only remote store with integrity protection and restricted access.
7. **Concurrency**: SQLite transactions and unique constraints cover the basic MVP, but production should add explicit transaction isolation/locking around the one-active-grant check and approval-to-grant transition.

## API overview

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/assets` | List known assets |
| POST | `/api/requests` | Vendor creates a request |
| GET | `/api/requests` | List requests visible to current role |
| POST | `/api/requests/{id}/approve` | Supervisor approval |
| POST | `/api/requests/{id}/reject` | Supervisor rejection |
| GET | `/api/grants` | List grants |
| POST | `/api/grants/{id}/revoke` | Supervisor/Admin revocation |
| GET | `/api/audit` | Supervisor/Admin audit events |

All API calls require `X-Actor` in this demo. This is not secure authentication.

## AI-use notes

Suggested disclosure to personalize before submission: “I used an AI assistant to help scaffold the initial project structure and documentation, then reviewed and tested the implementation. I remain responsible for the design decisions and can explain the code.” Only submit a statement that accurately reflects your actual AI use.

## Before submitting

- Run the tests and manually walk through medium-risk and high-risk approval flows.
- Replace demo identity selection with production-grade authentication if extending beyond this take-home.
- Review every file and ensure you can explain it in the interview.
- The case brief requests a public GitHub repository link, optional Part B only if applicable, and a few lines of AI-use notes. It does not request a ZIP attachment specifically.
