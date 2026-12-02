"""
app/main.py - the PaperTrail ERP web app (FastAPI backend, Person 4, Manisha).

Run it with:   python -m app.run            (real outputs/ from Person 1 and 2)
               python -m app.run --demo     (fictional demo data, nothing real touched)
Then open http://127.0.0.1:8000

The only way anything leaves the company is the Send button on a client-message card, through the
same /api/items/<id>/action endpoint as every other click (checked by app/guardrails.py).
There is no endpoint that forwards, deletes or pays anything.
"""

from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ledger, projects, schedule, service
from .config import settings
from .guardrails import ALLOWED_ACTIONS, GuardrailError

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="PaperTrail ERP", docs_url="/api/docs", redoc_url=None)


CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; script-src 'self'; "
       "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class SecurityHeaders:
    """Adds the safety headers to every response.

    Untrusted email text can never run as code in the page: no inline scripts, no outside sources.
    Written as plain ASGI middleware (not @app.middleware) so that stopping the server with Ctrl+C
    while the browser still has a request open closes quietly instead of printing a traceback.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])
                           if k.lower() not in (b"content-security-policy", b"x-content-type-options",
                                                b"referrer-policy", b"cache-control")
                           or (k.lower() == b"cache-control" and not (path == "/" or path.startswith("/static/")))]
                headers += [(b"content-security-policy", CSP.encode()),
                            (b"x-content-type-options", b"nosniff"),
                            (b"referrer-policy", b"no-referrer")]
                if path == "/" or path.startswith("/static/"):
                    headers.append((b"cache-control", b"no-cache"))   # never mix an old app.js with a new page
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeaders)


@app.exception_handler(GuardrailError)
async def guardrail_error(request: Request, exc: GuardrailError):
    return JSONResponse(status_code=400, content={"error": str(exc)})


# ---- pages -----------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---- review queue ----------------------------------------------------------------------

TABS = {"receipts": {"receipt"}, "inbox": {"email", "enquiry", "quote", "flag", "ask_project", "payment"}}


@app.get("/api/info")
def info():
    return {"demo": settings.demo, "mode": settings.mode, "suffix": settings.suffix,
            "reviewer": settings.reviewer, "counts": service.counts(),
            "allowed_actions": {k: sorted(v) for k, v in ALLOWED_ACTIONS.items()},
            "projects": [{"id": p["id"], "name": p["name"], "client": p["client"]}
                         for p in ledger.load_registry()],
            "gmail_drafts": settings.gmail_drafts, "gmail_send": settings.gmail_send,
            "open_quotes": ledger.open_quotes()}


class AgentRunBody(BaseModel):
    source: str = "sample"
    email_ids: list[str] | None = None
    limit: int = 25


@app.post("/api/agent/run")
def agent_run(body: AgentRunBody):
    """Run the email agent as one LangGraph graph per email, up to the human-review pauses."""
    return service.run_agent(body.source, body.email_ids, min(max(body.limit, 1), 50))


@app.post("/api/agent/start")
def agent_start(body: AgentRunBody):
    """Start the email agent in the background; the page polls /api/agent/progress."""
    return service.start_agent_run(body.source, body.email_ids, min(max(body.limit, 1), 50))


@app.get("/api/agent/progress")
def agent_progress():
    return service.agent_progress()


@app.post("/api/agent/stop")
def agent_stop():
    """Stop after the email the agent is reading now (that one is finished, not cut off)."""
    return service.stop_agent_run()


@app.get("/api/agent/trace/{email_id}")
def agent_trace(email_id: str):
    t = service.email_trace(email_id)
    if not t:
        raise HTTPException(404, "this email was not run through the email graph")
    return t


@app.post("/api/sync")
def sync():
    return service.sync()


@app.get("/api/items")
def items(tab: str = "receipts", done: bool = False):
    if tab not in TABS:
        raise HTTPException(404, "unknown tab")
    return [i.model_dump(mode="json") for i in service.list_items(TABS[tab], include_done=done)]


@app.get("/api/items/{item_id}")
def item(item_id: str):
    i = service.get_item(item_id)
    if not i:
        raise HTTPException(404, "card not found")
    return i.model_dump(mode="json")


class ActionBody(BaseModel):
    action: str
    project_id: str | None = None
    edits: dict = {}
    reply_body: str | None = None
    closes_quote: str | None = None
    confirm_send: bool = False
    sender_checked: bool = False


@app.post("/api/items/{item_id}/action")
def act(item_id: str, body: ActionBody):
    try:
        item = service.decide(item_id, body.model_dump())
    except KeyError:
        raise HTTPException(404, "card not found")
    return item.model_dump(mode="json")


class FillBody(BaseModel):
    body: str
    sender_checked: bool = False


@app.post("/api/items/{item_id}/fill-amounts")
def fill_amounts(item_id: str, body: FillBody):
    """Fills the money blanks in a reply draft from the project records. Sends nothing."""
    try:
        return service.fill_amounts(item_id, body.body, body.sender_checked)
    except KeyError:
        raise HTTPException(404, "card not found")


@app.get("/api/items/{item_id}/image/{index}")
def item_image(item_id: str, index: int = 0):
    p = service.item_file(item_id, "image", index)
    if not p:
        raise HTTPException(404, "no image")
    return FileResponse(p)


@app.get("/api/items/{item_id}/source")
def item_source(item_id: str):
    p = service.item_file(item_id, "source")
    if not p:
        raise HTTPException(404, "no file")
    return FileResponse(p, filename=p.name)


# ---- upload and payments ---------------------------------------------------------------

@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...), note: str = Form("")):
    if len(files) > 20:
        raise GuardrailError("Upload at most 20 files at a time")
    data = [(f.filename or "upload", await f.read()) for f in files]
    created = service.upload(data, note)
    return [i.model_dump(mode="json") for i in created]


class PaymentBody(BaseModel):
    project_id: str = ""
    amount: str
    date: str = ""
    method: str = ""
    note: str = ""
    email_id: str = ""


@app.post("/api/payments")
def payment(body: PaymentBody):
    item = service.new_payment(project_id=body.project_id, amount=body.amount, when=body.date,
                               method=body.method, note=body.note, email_id=body.email_id)
    return item.model_dump(mode="json")


# ---- dashboard and log -----------------------------------------------------------------

class ProjectBody(BaseModel):
    name: str
    client: str
    client_email: str
    aliases: str = ""
    contract: str = "0"
    received: str = "0"
    id: str = ""


@app.post("/api/projects")
def add_project(body: ProjectBody):
    """New project from the Dashboard form: checked, then written to project_registry.json."""
    return projects.add_project(body.model_dump())


@app.post("/api/quotes")
async def add_quote(supplier: str = Form(...), amount: str = Form(...), tax: str = Form("plus_tax"),
                    valid_until: str = Form(""), description: str = Form(""), project_id: str = Form(""),
                    file: UploadFile | None = File(None)):
    """A quote typed in by hand becomes a quote card that waits for confirmation in the Inbox."""
    f = (file.filename or "quote", await file.read()) if file and file.filename else None
    item = service.new_quote({"supplier": supplier, "amount": amount, "tax": tax, "valid_until": valid_until,
                              "description": description, "project_id": project_id}, f)
    return item.model_dump(mode="json")


@app.get("/api/dashboard")
def dashboard():
    d = ledger.project_summaries()
    d["schedule"] = schedule.overview()
    return d


@app.get("/api/projects/{project_id}")
def project_page(project_id: str):
    try:
        detail = ledger.project_detail(project_id)
    except KeyError:
        raise HTTPException(404, "unknown project")
    waiting = [i for i in service.list_items()
               if (i.match and i.match.project_id == project_id)]
    detail["waiting"] = [{"id": i.id, "kind": i.kind, "title": i.title, "flags": len(i.flags),
                          "tab": "receipts" if i.kind == "receipt" else "inbox"} for i in waiting]
    activity = []
    for row in ledger.read_log(500):
        d = row["details"]
        if isinstance(d, dict) and project_id in (d.get("project"), d.get("project_id")):
            activity.append(row)
    detail["activity"] = activity[:30]
    detail["schedule"] = schedule.analyse(schedule.get(project_id))
    return detail


class ScheduleBody(BaseModel):
    start: str
    promised_end: str
    milestones: list[dict] = []


@app.put("/api/projects/{project_id}/schedule")
def save_schedule(project_id: str, body: ScheduleBody):
    """Dates and milestones typed in by the owner. No AI involved."""
    try:
        sched = schedule.save(project_id, body.model_dump(), settings.reviewer)
    except KeyError:
        raise HTTPException(404, "unknown project")
    return schedule.analyse(sched)


@app.get("/api/files/filed")
def filed_file(path: str):
    p = ledger.filed_document(path)
    if not p:
        raise HTTPException(404, "no file")
    return FileResponse(p, filename=p.name)


@app.get("/api/log")
def action_log(limit: int = 100):
    return ledger.read_log(min(max(limit, 1), 500))


@app.get("/api/ledger/{sheet}")
def ledger_rows(sheet: str):
    if sheet not in ledger.SHEETS:
        raise HTTPException(404, "unknown sheet")
    return ledger.read_rows(sheet)


# ---- Read a quote file to fill the Add a quote form (nothing is saved) -------------------------

@app.post("/api/quotes/read")
async def read_quote_file(file: UploadFile = File(...)):
    """Suggest the Add a quote fields from a quote PDF or photo. Nothing is saved: the human checks
    the form, and the quote is still a card that must be confirmed."""
    import tempfile
    from . import quote_reader
    name = Path(file.filename or "quote").name
    if Path(name).suffix.lower() not in (".pdf", ".jpg", ".jpeg", ".png", ".webp"):
        raise HTTPException(400, "Choose a PDF or a photo (jpg, png, webp)")
    data = await file.read()
    if not data or len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "The file is empty or larger than 15 MB")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ("quote" + Path(name).suffix.lower())
        path.write_bytes(data)
        return quote_reader.read_quote(path, Path(tmp))


# ---- Ask the documents (RAG, read-only) ---------------------------------------------------

class AskBody(BaseModel):
    question: str
    project_id: str | None = None          # None = all projects
    mode: str = "auto"                     # auto | keyword | embeddings | hybrid


@app.post("/api/ask")
def ask_documents(body: AskBody):
    """Answer a question from contracts, emails and filed documents, with citations.
    Read-only: nothing is filed, changed or sent."""
    from . import rag
    try:
        result = rag.ask(body.question, body.project_id or None, body.mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    ledger.log("document_question", {"project": body.project_id or "all", "question": result["question"],
                                     "found": result["found"], "answered_by": result["answered_by"],
                                     "search": result["search"],
                                     "sources": [c["title"] for c in result["citations"] if c["cited"]]})
    return result


@app.get("/api/ask/status")
def ask_status():
    from . import rag
    return rag.status()


@app.get("/api/ask/source/{chunk_id}")
def ask_source(chunk_id: str):
    """The original file behind a citation (only files inside the indexed folders)."""
    from . import rag
    p = rag.source_file(chunk_id)
    if p is None:
        raise HTTPException(404, "no file for this source")
    media = {".pdf": "application/pdf", ".md": "text/plain; charset=utf-8",
             ".txt": "text/plain; charset=utf-8"}.get(p.suffix.lower(), "application/octet-stream")
    return FileResponse(p, media_type=media, content_disposition_type="inline")
