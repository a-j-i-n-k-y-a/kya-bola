"""Phone calls the agent makes itself: remind the parent, check it was done, report to the child.

1. A confirmed reminder adds a "remind" call at its time.   2. tick() runs every few seconds and places calls that are due.
3. Sarvam tells call_result() if it was answered.           4. Answered "remind" -> a "check" call later.
5. The parent's answer is saved by the update_errand tool.  6. tick() then adds one "report" call to the child.
"""
import os
import secrets
from datetime import datetime, timedelta

import httpx

from . import db, rules

CHECK_AFTER = int(os.environ.get("CHECK_AFTER") or 45)  # minutes from the reminder to "did you do it?"
RETRY_AFTER = 10      # minutes to wait when nobody picks up
MAX_TRIES = 3
TOO_LATE = 30         # if this Mac was off and a reminder is this late, do not call; tell the child
GATHER = 60           # hold a report if another reminder for the child is due this soon
LOST_AFTER = 15       # no result from Sarvam after this long: decide without it
REPORT_HOURS = (8, 21)
SETTINGS = ("SARVAM_AGENTS_API_KEY", "SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID", "SARVAM_APP_ID", "SARVAM_APP_VERSION",
            "SARVAM_CONNECTION_ID", "AGENT_NUMBER", "PUBLIC_URL")
OPENING = {
    "Marathi": "नमस्कार {name}, मी क्या बोला, तुमच्या कुटुंबाची एआय सहाय्यक. एक मिनिट बोलू शकतो का?",
    "Hindi": "नमस्कार {name}, मैं क्या बोला, आपके परिवार की एआई सहायक। क्या एक मिनट बात कर सकते हैं?",
    "English": "Namaskar {name}, this is Kya Bola, your family's AI assistant. Do you have a minute?",
}
MOTHER, FATHER = {"aai", "mother", "mom", "mummy", "maa", "ma"}, {"baba", "father", "dad", "papa", "daddy"}


def stamp(moment):
    return moment.astimezone(rules.IST).isoformat(timespec="seconds")


def find_person(con, name, who):
    word = (name or "").strip().lower()
    if word in ("me", "myself", "self"):
        return who
    word = "aai" if word in MOTHER else "baba" if word in FATHER else word
    row = con.execute("SELECT * FROM people WHERE name = ? COLLATE NOCASE", (word,)).fetchone()
    return dict(row) if row else None


def why_not(person):
    """Why this person cannot be phoned, or None. This is the only gate before a real call."""
    if os.environ.get("LIVE_CALLS", "").lower() != "true":
        return "calls are switched off"
    if any(not os.environ.get(s) for s in SETTINGS):
        return "calling is not fully set up"
    if not person["phone"]:
        return f"{person['name']}'s number is not saved"
    allowed = {rules.normal_phone(n) for n in os.environ.get("ALLOWED_NUMBERS", "").split(",")} - {None}
    return None if person["phone"] in allowed else f"{person['name']}'s number is not on the allowed list"


def add_call(con, kind, person_id, due, errand_id=None):
    con.execute("INSERT INTO calls (kind, person_id, errand_id, due, token) VALUES (?,?,?,?,?)",
                (kind, person_id, errand_id, stamp(due), secrets.token_urlsafe(24)))


def schedule_reminder(con, errand, person):
    due = datetime.fromisoformat(f"{errand['day']}T{errand['time']}").replace(tzinfo=rules.IST)
    add_call(con, "remind", person["id"], due, errand["id"])


def results_for(con, child_id):
    return [dict(r) for r in con.execute("SELECT * FROM errands WHERE asked_by = ? AND outcome IS NOT NULL AND reported = 0 ORDER BY id", (child_id,))]


def result_line(e):
    said = {"done": f"{e['person']} says this is done", "not_done": f"{e['person']} says this is not done",
            "unclear": f"{e['person']} was reminded, but did not give a clear answer",
            "not_reached": f"{e['person']} could not be reached by phone", "too_late": "The reminder call could not be made in time"}
    return f"{said[e['outcome']]}: {e['problem']}"


def purpose(con, call):
    """What the agent must do on a call it placed. Written by code, not by the model."""
    if call["kind"] == "report":
        lines = ". ".join(result_line(e) for e in results_for(con, call["person_id"]))
        return f"OUTGOING CALL to give news. Tell them exactly this, adding nothing: {lines}. If someone was not reached, suggest they phone them."
    e = dict(con.execute("SELECT e.*, p.name AS asker, p.id AS asker_id FROM errands e JOIN people p ON p.id = e.asked_by WHERE e.id = ?", (call["errand_id"],)).fetchone())
    own = e["asker_id"] == call["person_id"]
    asked = "They asked for this reminder themselves." if own else f"Say {e['asker']} asked for this, and that you will let {e['asker']} know."
    if call["kind"] == "remind":
        return (f"OUTGOING CALL to remind them, errand {e['id']}: {e['problem']}. {asked} Remind them once, kindly. If they say it is already done, call "
                "update_errand done. If they refuse, call update_errand not_done. If they will do it soon, call nothing: say you will ring later to ask.")
    return (f"OUTGOING CALL to ask if this was done, errand {e['id']}: {e['problem']}. {asked} Ask one question: did they do it? "
            "Yes: call update_errand done. No or not yet: call update_errand not_done. Unclear: ask once more. Do not scold.")


def on_the_line(con, person_id, call_id):
    """The call we placed to this person that has just been picked up, if any."""
    row = con.execute("SELECT * FROM calls WHERE person_id = ? AND state = 'ringing' ORDER BY id LIMIT 1", (person_id,)).fetchone()
    if row:
        con.execute("UPDATE calls SET picked_up = 1, call_id = ? WHERE id = ?", (call_id, row["id"]))
    return dict(row) if row else None


def close_reminder(con, errand_id, outcome):
    """No answer came from the parent, so code closes the reminder with the honest reason."""
    from . import service
    e = service.get_errand(con, errand_id)
    if e["outcome"] is None and e["state"] != "cancelled":
        service.finish_reminder(con, e, outcome, {"name": "Kya Bola"}, None)


def call_ended(con, call, answered):
    from . import service
    if call["state"] != "ringing":
        return
    service.log(con, call["call_id"], "Kya Bola", "call_result", f"{call['kind']} call {'answered' if answered else 'not answered'}")
    if not answered and call["tries"] < MAX_TRIES:
        con.execute("UPDATE calls SET state = 'waiting', picked_up = 0, due = ? WHERE id = ?",
                    (stamp(rules.now() + timedelta(minutes=RETRY_AFTER)), call["id"]))
        return
    con.execute("UPDATE calls SET state = ? WHERE id = ?", ("finished" if answered else "gave_up", call["id"]))
    if call["kind"] == "report":
        if answered:
            con.execute("UPDATE errands SET reported = 1 WHERE reported_in = ?", (call["id"],))
        return  # Not answered: they hear it the next time they ring in.
    if not answered:
        close_reminder(con, call["errand_id"], "not_reached")
    elif call["kind"] == "check":
        close_reminder(con, call["errand_id"], "unclear")
    else:
        e = service.get_errand(con, call["errand_id"])
        if e["state"] == "booked":
            service.move_errand(con, e, "parent_informed", {"name": "Kya Bola"}, call["call_id"])
            add_call(con, "check", call["person_id"], rules.now() + timedelta(minutes=CHECK_AFTER), e["id"])


def call_result(token, status):
    with db.connect() as con:
        row = con.execute("SELECT * FROM calls WHERE token = ?", (token,)).fetchone()
        if not row:
            return False
        call_ended(con, dict(row), status == "connected")
        return True


def add_reports(con):
    now = rules.now()
    for child in con.execute("SELECT * FROM people WHERE role = 'child'").fetchall():
        fresh = [e for e in results_for(con, child["id"]) if e["reported_in"] is None]
        soon = con.execute("SELECT 1 FROM calls c JOIN errands e ON e.id = c.errand_id WHERE e.asked_by = ? AND c.person_id != ? "
                           "AND c.state IN ('waiting','ringing') AND c.due < ?", (child["id"], child["id"], stamp(now + timedelta(minutes=GATHER)))).fetchone()
        if not fresh or soon:
            continue
        due = now
        if now.hour >= REPORT_HOURS[1]:
            due = (now + timedelta(days=1)).replace(hour=REPORT_HOURS[0], minute=0)
        elif now.hour < REPORT_HOURS[0]:
            due = now.replace(hour=REPORT_HOURS[0], minute=0)
        add_call(con, "report", child["id"], due)
        report = con.execute("SELECT last_insert_rowid()").fetchone()[0]
        for e in fresh:
            con.execute("UPDATE errands SET reported_in = ? WHERE id = ?", (report, e["id"]))


def pick_due(con):
    """Tidy up, then claim at most one call to place now."""
    from . import service
    now = rules.now()
    for row in con.execute("SELECT * FROM calls WHERE state = 'ringing' AND placed < ?", (stamp(now - timedelta(minutes=LOST_AFTER)),)).fetchall():
        call_ended(con, dict(row), bool(row["picked_up"]))
    add_reports(con)
    for row in con.execute("SELECT * FROM calls WHERE state = 'waiting' AND due <= ? ORDER BY due", (stamp(now),)).fetchall():
        call = dict(row)
        person = dict(con.execute("SELECT * FROM people WHERE id = ?", (call["person_id"],)).fetchone())
        if call["kind"] == "report":
            needed = bool(results_for(con, person["id"]))
        else:
            needed = service.get_errand(con, call["errand_id"])["state"] in ("booked", "parent_informed")
        if not needed:
            con.execute("UPDATE calls SET state = 'not_needed' WHERE id = ?", (call["id"],))
            continue
        blocked = why_not(person)
        late = now - datetime.fromisoformat(call["due"]) > timedelta(minutes=TOO_LATE)
        if blocked or late and call["kind"] != "report":
            con.execute("UPDATE calls SET state = 'blocked' WHERE id = ?", (call["id"],))
            service.log(con, None, "Kya Bola", "call_not_made", f"{call['kind']} call to {person['name']}: {blocked or 'too late'}")
            if call["kind"] != "report":
                close_reminder(con, call["errand_id"], "too_late" if call["kind"] == "remind" else "unclear")
            continue
        if con.execute("SELECT 1 FROM calls WHERE person_id = ? AND state = 'ringing'", (person["id"],)).fetchone():
            continue
        con.execute("UPDATE calls SET state = 'ringing', tries = tries + 1, placed = ? WHERE id = ?", (stamp(now), call["id"]))
        service.log(con, None, "Kya Bola", "calling", f"{call['kind']} call to {person['name']}")
        return call, person
    return None


def place(call, person):
    """Ask Sarvam to ring one person. True unless Sarvam clearly refused."""
    env = os.environ
    url = f"https://apps.sarvam.ai/api/outbounds/v1/orgs/{env['SARVAM_ORG_ID']}/workspaces/{env['SARVAM_WORKSPACE_ID']}/outbounds"
    body = {"app_config": {"app_id": env["SARVAM_APP_ID"], "app_version": int(env["SARVAM_APP_VERSION"]),
                           "connection_config": {"connection_id": env["SARVAM_CONNECTION_ID"], "agent_phone_number": env["AGENT_NUMBER"]},
                           "app_overrides": {"initial_bot_message": OPENING[person["language"]].format(name=person["name"]),
                                             "initial_language_name": person["language"]}},
            "user_config": {"user_phone_number": person["phone"]},
            "webhook_config": {"url": f"{env['PUBLIC_URL'].rstrip('/')}/calls/{call['token']}"}}
    try:
        return httpx.post(url, json=body, headers={"X-API-Key": env["SARVAM_AGENTS_API_KEY"]}, timeout=20).status_code < 400
    except httpx.TimeoutException:
        return True  # It may be ringing. Never risk ringing twice; LOST_AFTER sorts it out.
    except httpx.HTTPError:
        return False


def tick():
    """Place every call that is due. The database is not locked while Sarvam is being asked."""
    while True:
        with db.connect() as con:
            picked = pick_due(con)
        if not picked:
            return
        if not place(*picked):
            call_result(picked[0]["token"], "failed")
