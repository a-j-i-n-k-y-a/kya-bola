"""The web server Sarvam's agent calls. Every tool needs the TOOLS_SECRET bearer token."""
import base64
import hmac
import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, BeforeValidator

from . import calls, db, rules, service


def load_env():
    file = Path(__file__).parent.parent / ".env"
    for line in file.read_text().splitlines() if file.exists() else []:
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip())


load_env()
db.setup()
TICK_SECONDS = 15


@asynccontextmanager
async def clock(app):
    """Our cron: every few seconds, place the calls that are due. The list is in the database, so a restart loses nothing."""
    stop = threading.Event()

    def loop():
        while not stop.wait(TICK_SECONDS):
            try:
                calls.tick()
            except Exception:
                logging.getLogger("uvicorn.error").exception("The call timer failed; it will try again")
    threading.Thread(target=loop, daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Kya Bola?", lifespan=clock, docs_url=None, redoc_url=None, openapi_url=None)


def for_agent(answer):
    """Sarvam shows the model only the text its reply template names, so put the whole answer in one field."""
    saved = "" if answer["ok"] and "digits" not in answer else "NOTHING WAS SAVED. "
    return {**answer, "reply": saved + json.dumps(answer, ensure_ascii=False)}


@app.exception_handler(RequestValidationError)
async def bad_details(request, error):
    fields = ", ".join(str(e["loc"][-1]) for e in error.errors())
    return JSONResponse(for_agent({"ok": False, "say": f"These details were not understood: {fields}. Ask the caller again."}))


def blank(v):
    """Voice agents send '', 'null' or an unfilled {{variable}} for things nobody said."""
    if isinstance(v, str):
        v = v.strip()
        if v.lower() in ("", "null", "none", "undefined", "unknown") or v.startswith("{{"):
            return None
    return v


def number(v):
    v = blank(v)
    if isinstance(v, str):
        v = v.lower().replace(",", "").replace("rs", "").replace("₹", "").strip(" .")
    return v


Words = Annotated[str | None, BeforeValidator(lambda v: None if blank(v) is None else str(blank(v)))]
Number = Annotated[int | None, BeforeValidator(number)]


class Call(BaseModel):
    caller: Words = None
    call_id: Words = None


class Errand(Call):
    errand_id: Number = None
    type: Words = None
    problem: Words = None
    person: Words = None
    contact: Words = None
    destination: Words = None
    day: Words = None
    time: Words = None
    target: Number = None
    limit: Number = None


class Confirm(Call):
    errand_id: Number
    caller_words: Words = None


class Update(Call):
    errand_id: Number
    action: Words = None
    amount: Number = None
    all_included: Annotated[bool, BeforeValidator(lambda v: blank(v) or False)] = False
    day: Words = None
    time: Words = None


class Save(Call):
    kind: Literal["contact", "message"]
    name: Words = None
    trade: Words = None
    phone: Words = None
    text: Words = None
    caller_words: Words = None


def check_secret(authorization: str = Header(default="")):
    secret = os.environ.get("TOOLS_SECRET", "")
    if not secret or not hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, "Not allowed")


def is_tester(caller):
    """Sarvam's text chat sends the developer's email, not a phone number. A phone call can never send this."""
    return bool(caller) and caller == os.environ.get("TEST_IDENTIFIER")


def find_caller(con, caller):
    phone = rules.normal_phone(caller)
    if phone:
        row = con.execute("SELECT * FROM people WHERE phone = ?", (phone,)).fetchone()
        if not row:
            vendor = con.execute("SELECT * FROM contacts WHERE phone = ? ORDER BY id LIMIT 1", (phone,)).fetchone()
            return {**dict(vendor), "role": "vendor"} if vendor else None
    elif is_tester(caller) or os.environ.get("PHONE_LIVE", "").lower() != "true":  # The browser tester has no phone number.
        name = os.environ.get("TEST_CALLER", "")
        row = con.execute("SELECT * FROM people WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        if not row:  # Rehearse a vendor call by text.
            vendor = con.execute("SELECT * FROM contacts WHERE name = ?", (name,)).fetchone()
            return {**dict(vendor), "role": "vendor"} if vendor else None
    else:  # A hidden number on a real call is a stranger.
        row = None
    return dict(row) if row else None


def run(tool, body, /, **args):
    """Find the caller, run one tool, and turn a broken rule into something the agent can say."""
    with db.connect() as con:
        who = find_caller(con, body.caller)
        if not who:
            return for_agent({"ok": False, "say": "This number is not in the family. Do nothing and share nothing."})
        if who["role"] == "vendor" and tool is not service.update_errand:
            return for_agent({"ok": False, "say": "This is a vendor. Talk only about the job you rang about. Share nothing else about the family."})
        con.execute("SAVEPOINT tool")
        try:
            return for_agent({"ok": True, **tool(con, who, body.call_id, **args)})
        except rules.RuleError as error:
            con.execute("ROLLBACK TO tool")
            service.log(con, body.call_id, who["name"], "refused", str(error))
            return for_agent({"ok": False, "say": str(error)})


tools = Depends(check_secret)


@app.post("/tools/load_caller", dependencies=[tools])
def load_caller(body: Call):
    with db.connect() as con:
        found = service.load_caller(con, find_caller(con, body.caller), body.call_id)
    # Sarvam saves these two and sends them with every later tool, so the model never fills them in.
    return {**found, "caller_ref": body.caller if is_tester(body.caller) else rules.normal_phone(body.caller) or "", "call_ref": body.call_id or ""}


@app.post("/tools/save_errand", dependencies=[tools])
def save_errand(body: Errand):
    return run(service.save_errand, body, **body.model_dump(exclude={"caller", "call_id"}))


@app.post("/tools/confirm_errand", dependencies=[tools])
def confirm_errand(body: Confirm):
    return run(service.confirm_errand, body, errand_id=body.errand_id, caller_words=body.caller_words)


@app.post("/tools/list_errands", dependencies=[tools])
def list_errands(body: Call):
    return run(service.list_errands, body)


@app.post("/tools/update_errand", dependencies=[tools])
def update_errand(body: Update):
    return run(service.update_errand, body, **body.model_dump(exclude={"caller", "call_id"}))


@app.post("/tools/save_info", dependencies=[tools])
def save_info(body: Save):
    if body.kind == "contact":
        return run(service.save_contact, body, name=body.name, trade=body.trade, phone=body.phone, caller_words=body.caller_words)
    return run(service.save_message, body, text=body.text, caller_words=body.caller_words)


@app.post("/tools/end_call", dependencies=[tools])
def end_call(body: Call):
    with db.connect() as con:
        return service.end_call(con, body.call_id)


@app.post("/calls/{token}")
def call_result(token: str, body: dict):
    """Sarvam reports how a call we placed ended. The long random token in the address is the password."""
    if not calls.call_result(token, body.get("status")):
        raise HTTPException(404)
    return {"ok": True}


@app.get("/health")
def health():
    return {"ok": True}


def board_password_ok(request):
    """True only if BOARD_PASSWORD is set and was typed correctly. The user name does not matter."""
    wanted = os.environ.get("BOARD_PASSWORD", "")
    kind, _, coded = request.headers.get("authorization", "").partition(" ")
    try:
        given = base64.b64decode(coded).split(b":", 1)[1]
    except (ValueError, IndexError):
        return False
    return len(wanted) >= 12 and kind.lower() == "basic" and hmac.compare_digest(given, wanted.encode())


def may_see_board(request: Request):
    """The board shows family data. On this computer it is open. From anywhere else it needs BOARD_PASSWORD, and without one it does not exist."""
    if board_password_ok(request):
        return
    forwarded = any(h in request.headers for h in ("x-forwarded-for", "forwarded", "cf-connecting-ip", "x-real-ip"))
    host = request.headers.get("host", "").rsplit(":", 1)[0]
    if forwarded or host not in ("localhost", "127.0.0.1") or request.client.host not in ("127.0.0.1", "::1"):
        if len(os.environ.get("BOARD_PASSWORD", "")) >= 12:
            raise HTTPException(401, headers={"WWW-Authenticate": 'Basic realm="Kya Bola board"'})
        raise HTTPException(404)


@app.get("/board.json", dependencies=[Depends(may_see_board)])
def board_data():
    with db.connect() as con:
        def rows(sql):
            return [dict(r) for r in con.execute(sql)]
        errands = rows("SELECT * FROM errands ORDER BY id DESC LIMIT 30")
        return {"errands": [{"id": e["id"], "state": e["state"], "details": service.describe(e), "offer": service.offer(e) if e["offer_day"] else ""} for e in errands],
                "contacts": rows("SELECT name, trade, trusted, last_price FROM contacts"),
                "talks": [{**t, "lines": json.loads(t["lines"] or "[]")} for t in rows("SELECT call_id, started, name, role, kind, errand_id, ended, tries, lines FROM talks ORDER BY started DESC LIMIT 40")],
                "calls": rows("SELECT c.kind, c.state, c.due, c.tries, c.errand_id, COALESCE(p.name, v.name) AS name FROM calls c LEFT JOIN people p ON p.id = c.person_id "
                              "LEFT JOIN contacts v ON v.id = c.contact_id WHERE c.state IN ('waiting', 'ringing') ORDER BY c.due LIMIT 20"),
                "changes": rows("SELECT at, who, action, detail FROM changes ORDER BY id DESC LIMIT 200")}


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(may_see_board)])
def board():
    return (Path(__file__).parent / "board.html").read_text()
