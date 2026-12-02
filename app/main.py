import asyncio, json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from .db import connect, init_db
from .domain import ASSETS, HIGH_RISK, VENDORS, SUPERVISORS, parse_time, decide

def utcnow():
    return datetime.now(timezone.utc)

def stamp(dt=None):
    return (dt or utcnow()).isoformat()

def audit(con, actor, action, entity_type, entity_id, detail):
    con.execute("INSERT INTO audit(actor,action,entity_type,entity_id,detail,occurred_at) VALUES(?,?,?,?,?,?)",
                (actor, action, entity_type, entity_id, detail, stamp()))

def refresh_expired():
    now = stamp()
    with connect() as con:
        rows = con.execute("SELECT id FROM grants WHERE status IN ('scheduled','active') AND end_at<=?", (now,)).fetchall()
        for row in rows:
            con.execute("UPDATE grants SET status='expired' WHERE id=?", (row["id"],))
            audit(con, "system", "grant.expired", "grant", row["id"], "Grant expired automatically at end of window.")
        con.execute("UPDATE grants SET status='active' WHERE status='scheduled' AND start_at<=? AND end_at>?", (now, now))

async def expiry_worker():
    while True:
        refresh_expired()
        await asyncio.sleep(2)

@asynccontextmanager
async def lifespan(app):
    init_db()
    task = asyncio.create_task(expiry_worker())
    yield
    task.cancel()

app = FastAPI(title="GateKeeper", version="1.0.0", lifespan=lifespan)

class RequestIn(BaseModel):
    asset_id: str
    reason: str = Field(min_length=5, max_length=500)
    start_at: str
    duration_minutes: int = Field(ge=15, le=240)

def actor_name(x_actor: str | None):
    if not x_actor:
        raise HTTPException(401, "Send X-Actor header.")
    return x_actor

@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse(PAGE)

@app.get("/api/assets")
def assets():
    return [{"id": k, **v} for k, v in ASSETS.items()]

@app.post("/api/requests")
def create_request(payload: RequestIn, x_actor: str | None = Header(None)):
    actor = actor_name(x_actor)
    if actor not in VENDORS:
        with connect() as con:
            audit(con, actor, "request.refused", "request", None, "Only registered vendors may request access.")
        raise HTTPException(403, "Only registered vendors may request access.")
    if payload.asset_id not in ASSETS:
        with connect() as con:
            audit(con, actor, "request.refused", "request", None, "Unknown asset.")
        raise HTTPException(400, "Unknown asset.")
    try:
        start = parse_time(payload.start_at)
    except ValueError as e:
        with connect() as con:
            audit(con, actor, "request.refused", "request", None, str(e))
        raise HTTPException(400, str(e))
    end = start.replace() + __import__("datetime").timedelta(minutes=payload.duration_minutes)
    if start <= utcnow():
        with connect() as con:
            audit(con, actor, "request.refused", "request", None, "Start time must be in the future.")
        raise HTTPException(400, "Start time must be in the future.")
    with connect() as con:
        existing = con.execute("""SELECT g.id FROM grants g JOIN requests r ON r.id=g.request_id
            WHERE g.vendor=? AND g.asset_id=? AND g.status IN ('scheduled','active') AND g.end_at>?""",
            (actor, payload.asset_id, stamp())).fetchone()
        if existing:
            audit(con, actor, "request.refused", "request", None, "Vendor already has an active or scheduled grant for this asset.")
            raise HTTPException(409, "You already have an active or scheduled grant for this asset.")
        cur = con.execute("""INSERT INTO requests(vendor,asset_id,reason,start_at,end_at,status,created_at)
            VALUES(?,?,?,?,?,'pending',?)""",
            (actor, payload.asset_id, payload.reason.strip(), stamp(start), stamp(end), stamp()))
        rid = cur.lastrowid
        audit(con, actor, "request.created", "request", rid, json.dumps({"asset":payload.asset_id,"start":stamp(start),"end":stamp(end)}))
        return {"id": rid, "status": "pending", "end_at": stamp(end)}

@app.get("/api/requests")
def list_requests(x_actor: str | None = Header(None)):
    actor = actor_name(x_actor)
    refresh_expired()
    with connect() as con:
        if actor in SUPERVISORS or actor == "Admin":
            rows = con.execute("""SELECT r.*, (SELECT COUNT(*) FROM approvals a WHERE a.request_id=r.id AND a.decision='approve') approvals
                FROM requests r ORDER BY r.id DESC""").fetchall()
        elif actor in VENDORS:
            rows = con.execute("SELECT * FROM requests WHERE vendor=? ORDER BY id DESC", (actor,)).fetchall()
        else:
            raise HTTPException(403, "Unknown user.")
        return [dict(r) for r in rows]

@app.post("/api/requests/{rid}/approve")
def approve(rid: int, x_actor: str | None = Header(None)):
    actor = actor_name(x_actor)
    if actor not in SUPERVISORS:
        with connect() as con: audit(con, actor, "approval.refused", "request", rid, "Only supervisors may approve.")
        raise HTTPException(403, "Only supervisors may approve.")
    refresh_expired()
    with connect() as con:
        row = con.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        if not row:
            audit(con, actor, "approval.refused", "request", rid, "Request not found.")
            raise HTTPException(404, "Request not found.")
        approvals = con.execute("SELECT supervisor FROM approvals WHERE request_id=? AND decision='approve'", (rid,)).fetchall()
        prior = {a["supervisor"] for a in approvals}
        result = decide(dict(row), actor, utcnow(), prior)
        if not result.allow:
            audit(con, actor, "approval.refused", "request", rid, result.reason)
            raise HTTPException(409, result.reason)
        con.execute("INSERT INTO approvals(request_id,supervisor,decision,decided_at) VALUES(?,?,'approve',?)", (rid,actor,stamp()))
        audit(con, actor, "request.approved", "request", rid, result.reason)
        count = len(prior) + 1
        if row["asset_id"] not in HIGH_RISK or count >= 2:
            con.execute("UPDATE requests SET status='approved' WHERE id=?", (rid,))
            con.execute("""INSERT INTO grants(request_id,vendor,asset_id,start_at,end_at,status)
                VALUES(?,?,?,?,?,'scheduled')""", (rid,row["vendor"],row["asset_id"],row["start_at"],row["end_at"]))
            gid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            audit(con, actor, "grant.created", "grant", gid, "Grant issued; activation and expiry are time-window based.")
            return {"status":"approved","grant_id":gid,"approvals":count}
        return {"status":"awaiting_second_approval","approvals":count}

@app.post("/api/requests/{rid}/reject")
def reject(rid: int, x_actor: str | None = Header(None)):
    actor = actor_name(x_actor)
    if actor not in SUPERVISORS:
        with connect() as con: audit(con, actor, "rejection.refused", "request", rid, "Only supervisors may reject.")
        raise HTTPException(403, "Only supervisors may reject.")
    with connect() as con:
        row = con.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        if not row: raise HTTPException(404, "Request not found.")
        if row["status"] != "pending": raise HTTPException(409, "Request is not pending.")
        con.execute("UPDATE requests SET status='rejected' WHERE id=?", (rid,))
        audit(con, actor, "request.rejected", "request", rid, "Supervisor rejected request.")
        return {"status":"rejected"}

@app.post("/api/grants/{gid}/revoke")
def revoke(gid: int, x_actor: str | None = Header(None)):
    actor = actor_name(x_actor)
    if actor not in SUPERVISORS and actor != "Admin":
        with connect() as con: audit(con, actor, "revocation.refused", "grant", gid, "Only supervisors or admin may revoke.")
        raise HTTPException(403, "Only supervisors or admin may revoke.")
    refresh_expired()
    with connect() as con:
        row = con.execute("SELECT * FROM grants WHERE id=?", (gid,)).fetchone()
        if not row: raise HTTPException(404, "Grant not found.")
        if row["status"] not in ("scheduled","active"): raise HTTPException(409, "Grant is not revocable.")
        con.execute("UPDATE grants SET status='revoked',revoked_at=?,revoked_by=? WHERE id=?", (stamp(),actor,gid))
        audit(con, actor, "grant.revoked", "grant", gid, "Grant revoked immediately.")
        return {"status":"revoked"}

@app.get("/api/grants")
def grants(x_actor: str | None = Header(None)):
    actor = actor_name(x_actor)
    refresh_expired()
    with connect() as con:
        if actor in SUPERVISORS or actor == "Admin":
            rows = con.execute("SELECT * FROM grants ORDER BY id DESC").fetchall()
        elif actor in VENDORS:
            rows = con.execute("SELECT * FROM grants WHERE vendor=? ORDER BY id DESC",(actor,)).fetchall()
        else: raise HTTPException(403,"Unknown user.")
        return [dict(r) for r in rows]

@app.get("/api/audit")
def audit_log(x_actor: str | None = Header(None)):
    actor = actor_name(x_actor)
    if actor not in SUPERVISORS and actor != "Admin": raise HTTPException(403,"Audit log is supervisor/admin only.")
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 500").fetchall()]

PAGE = r"""
<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GateKeeper · Access control</title>
<style>
:root{font-family:Inter,system-ui,sans-serif;color:#18212b;background:#f4f7f8}*{box-sizing:border-box}
body{margin:0}.top{background:#101b24;color:white;padding:24px max(22px,calc((100vw - 1120px)/2));display:flex;justify-content:space-between;align-items:center}
.brand{font-weight:800;letter-spacing:.12em}.brand span{color:#32c69a}.sub{color:#a8bbc5;font-size:12px;margin-top:5px}
main{max-width:1120px;margin:28px auto;padding:0 20px}.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
select,input,textarea,button{font:inherit;border:1px solid #d4dee2;border-radius:9px;padding:10px;background:white}
button{cursor:pointer;background:#087e67;color:white;border:0;font-weight:650}button.secondary{background:#e6efed;color:#176c5a}button.danger{background:#b23b43}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:20px}.panel{background:white;border:1px solid #e3eaed;border-radius:14px;padding:18px;box-shadow:0 4px 16px #15252c08}
h2{font-size:16px;margin:0 0 14px}.muted{color:#6c7b83;font-size:13px}.row{padding:13px 0;border-top:1px solid #edf1f2}.row:first-child{border:0}
.pill{display:inline-block;border-radius:20px;background:#edf4f2;padding:4px 8px;font-size:11px;font-weight:700}.actions{display:flex;gap:7px;margin-top:8px;flex-wrap:wrap}
label{display:block;font-size:12px;color:#61727a;margin:9px 0 4px}input,select,textarea{width:100%}textarea{min-height:70px}
.notice{padding:10px;border-radius:8px;background:#edf7f4;color:#176c5a;margin:12px 0;font-size:13px}
@media(max-width:760px){.grid{grid-template-columns:1fr}.top{align-items:flex-start;gap:12px;flex-direction:column}}
</style></head><body><header class="top"><div><div class="brand">SKOPIA <span>AI</span> · GATEKEEPER</div><div class="sub">Time-bound vendor access · demo environment</div></div>
<div class="toolbar"><label style="color:#c5d2d8;margin:0">Signed in as</label><select id="actor" style="width:auto" onchange="load()"><option>Karan</option><option>Meera</option><option>Asha</option><option>Joel</option><option>Admin</option></select></div></header>
<main><div class="notice">Simulation only — no VPN, PLC or plant device is connected. Select a demo identity to explore role-based workflows.</div>
<div class="grid"><section class="panel"><h2>Request asset access</h2><div id="requestForm">
<label>Asset</label><select id="asset"></select><label>Reason</label><textarea id="reason" placeholder="Explain the maintenance task (at least 5 characters)"></textarea>
<label>Start time</label><input id="start" type="datetime-local"><label>Duration (15–240 minutes)</label><input id="duration" type="number" min="15" max="240" value="60">
<div class="actions"><button onclick="createRequest()">Submit request</button></div></div><div id="msg"></div></section>
<section class="panel"><h2>Requests</h2><div id="requests" class="muted">Loading…</div></section>
<section class="panel"><h2>Grants</h2><div id="grants" class="muted">Loading…</div></section>
<section class="panel"><h2>Audit trail</h2><div id="audit" class="muted">Supervisor/admin view only.</div></section></div></main>
<script>
const $=id=>document.getElementById(id), actor=()=>$('actor').value;
async function api(path,method='GET',body){let r=await fetch('/api'+path,{method,headers:{'Content-Type':'application/json','X-Actor':actor()},body:body?JSON.stringify(body):undefined});let d=await r.json();if(!r.ok)throw Error(d.detail||'Request failed');return d}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function load(){try{
let assets=await api('/assets');$('asset').innerHTML=assets.map(a=>`<option value="${a.id}">${a.id} · ${a.name} (${a.risk})</option>`).join('');
let rs=await api('/requests');$('requests').innerHTML=rs.map(r=>`<div class="row"><b>#${r.id} · ${esc(r.asset_id)}</b> <span class="pill">${esc(r.status)}</span><div class="muted">${esc(r.vendor)} · ${esc(r.reason)}<br>${esc(r.start_at)} → ${esc(r.end_at)}</div>${['Asha','Joel'].includes(actor())&&r.status==='pending'?`<div class="actions"><button onclick="act('/requests/${r.id}/approve')">Approve</button><button class="danger" onclick="act('/requests/${r.id}/reject')">Reject</button></div>`:''}</div>`).join('')||'No requests yet.';
let gs=await api('/grants');$('grants').innerHTML=gs.map(g=>`<div class="row"><b>Grant #${g.id} · ${esc(g.asset_id)}</b> <span class="pill">${esc(g.status)}</span><div class="muted">${esc(g.vendor)} · ${esc(g.start_at)} → ${esc(g.end_at)}</div>${['Asha','Joel','Admin'].includes(actor())&&['active','scheduled'].includes(g.status)?`<div class="actions"><button class="danger" onclick="act('/grants/${g.id}/revoke')">Revoke</button></div>`:''}</div>`).join('')||'No grants yet.';
if(['Asha','Joel','Admin'].includes(actor())){let a=await api('/audit');$('audit').innerHTML=a.map(x=>`<div class="row"><b>${esc(x.action)}</b><div class="muted">${esc(x.occurred_at)} · ${esc(x.actor)} · ${esc(x.detail)}</div></div>`).join('')||'No events yet.'}else $('audit').innerHTML='Audit trail is restricted to supervisors and admin.';
$('requestForm').style.display=['Karan','Meera'].includes(actor())?'block':'none';
}catch(e){$('msg').textContent=e.message}}
async function createRequest(){try{let start=new Date($('start').value);await api('/requests','POST',{asset_id:$('asset').value,reason:$('reason').value,start_at:start.toISOString(),duration_minutes:Number($('duration').value)});$('msg').textContent='Request submitted.';load()}catch(e){$('msg').textContent=e.message}}
async function act(path){try{let result=await api(path,'POST');$('msg').textContent=JSON.stringify(result);load()}catch(e){$('msg').textContent=e.message}}
$('start').value=new Date(Date.now()+3600000-new Date().getTimezoneOffset()*60000).toISOString().slice(0,16);load();
</script></body></html>
"""
