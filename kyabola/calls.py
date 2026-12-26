"""Phone calls the agent makes itself. The list of calls is in the database; tick() places the ones that are due.

remind -> check             ring the parent, then ask later if it was done
vendor_ask                  ask a vendor for a price and time. Plain code decides what may be accepted
  -> decide                 only if the child has to choose (price too high, vendor refused, nobody reached)
  -> agree                  ask the parent if the day and time suit them
  -> vendor_confirm         tell the vendor it is booked      (vendor_cancel: tell them it is off)
summary                     once a day: what was done, and what needs the child's answer
"""
import json
import logging
import os
import secrets
from datetime import datetime, timedelta

import httpx

from . import db, rules, speech

CHECK_AFTER = int(os.environ.get("CHECK_AFTER") or 45)  # minutes from the reminder to "did you do it?"
# Nobody picked up: minutes to wait before each new try. When the list runs out, no_answer() hands it to the child.
RETRY = {
    "remind": [5, 10, 15],            # A tablet cannot wait, so the child is rung within about half an hour.
    "check": [10, 30, 60],
    "agree": [5, 15, 30],
    "vendor_ask": [5, 15, 30, 60],
    "vendor_confirm": [5, 15, 30, 60],
    "vendor_cancel": [5, 15, 30, 60],
    "decide": [3, 10, 30, 60],        # A vendor is waiting for this answer.
    "summary": [10, 30],
}
BUSY = 3                              # The line was engaged, so they are near the phone.
# Picked up, but the call ended with nothing settled ("I am busy"): minutes to wait before ringing again.
CALL_AGAIN = {"decide": [30, 120], "vendor_ask": [15], "vendor_confirm": [10]}
TOO_LATE = 30                 # if this Mac was off and a reminder is this late, do not call; tell the child
LOST_AFTER = 15               # no result from Sarvam after this long: decide without it
VENDOR_HOURS = (9, 19)
FAMILY_HOURS = (8, 21)
SUMMARY_HOUR = 20
SETTINGS = ("SARVAM_AGENTS_API_KEY", "SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID", "SARVAM_APP_ID", "SARVAM_APP_VERSION",
            "SARVAM_CONNECTION_ID", "AGENT_NUMBER", "PUBLIC_URL")
MOTHER, FATHER = {"aai", "mother", "mom", "mummy", "maa", "ma"}, {"baba", "father", "dad", "papa", "daddy"}
AGENT = {"name": "Kya Bola", "role": "agent"}


def stamp(moment):
    return moment.astimezone(rules.IST).isoformat(timespec="seconds")


def next_slot(hours, now=None):
    """Now, or the next time these hours start."""
    now = now or rules.now()
    if hours[0] <= now.hour < hours[1]:
        return now
    day = now if now.hour < hours[0] else now + timedelta(days=1)
    return day.replace(hour=hours[0], minute=0, second=0, microsecond=0)


# People
def one(con, sql, *args):
    row = con.execute(sql, args).fetchone()
    return dict(row) if row else None


def find_person(con, name, who):
    word = (name or "").strip().lower()
    if word in ("me", "myself", "self"):
        return who
    word = "aai" if word in MOTHER else "baba" if word in FATHER else word
    return one(con, "SELECT * FROM people WHERE name = ? COLLATE NOCASE", word)


def child_for(con, e):
    """The child who hears about this errand: whoever asked, or the first child if a parent asked."""
    return one(con, "SELECT * FROM people WHERE role = 'child' ORDER BY id = ? DESC, id LIMIT 1", e["asked_by"])


def parent_for(con, e):
    named = find_person(con, e["person"], None)
    if named and named["role"] == "parent":
        return named
    return one(con, "SELECT * FROM people WHERE role = 'parent' ORDER BY phone IS NULL, id LIMIT 1")


def contact_for(con, e):
    return one(con, "SELECT * FROM contacts WHERE name = ?", e["contact"] or "")


def live():
    return os.environ.get("LIVE_CALLS", "").lower() == "true"


def why_not(person):
    """Why this person cannot be phoned, or None. This is the only gate before a real call."""
    if not person["phone"]:
        return f"{person['name']}'s number is not saved"
    if not person.get("trusted", 1):
        return f"the child has not approved {person['name']} yet"
    if not live():
        return "calls are switched off"
    if any(not os.environ.get(s) for s in SETTINGS):
        return "calling is not fully set up"
    allowed = {rules.normal_phone(n) for n in os.environ.get("ALLOWED_NUMBERS", "").split(",")} - {None}
    return None if person["phone"] in allowed else f"{person['name']}'s number is not on the allowed list"


def parent_out_of_reach(con, e):
    parent = parent_for(con, e)
    return bool(e["note"] or not parent["phone"] or live() and why_not(parent))


# Adding calls
def add_call(con, kind, due, errand_id=None, person_id=None, contact_id=None):
    con.execute("INSERT INTO calls (kind, person_id, contact_id, errand_id, due, token) VALUES (?,?,?,?,?,?)",
                (kind, person_id, contact_id, errand_id, stamp(due), secrets.token_urlsafe(24)))


def open_call(con, errand_id, *kinds):
    return one(con, f"SELECT * FROM calls WHERE errand_id = ? AND kind IN ({','.join('?' * len(kinds))}) AND state IN ('waiting','ringing')", errand_id, *kinds)


def schedule_reminder(con, errand, person):
    due = datetime.fromisoformat(f"{errand['day']}T{errand['time']}").replace(tzinfo=rules.IST)
    add_call(con, "remind", due, errand["id"], person_id=person["id"])


def ring_vendor(con, e, kind="vendor_ask"):
    """Queue a call to the errand's vendor. Returns what the agent may say about it."""
    contact = contact_for(con, e)
    if not contact or not contact["phone"]:
        who = e["contact"] or "someone for this job"
        return f"You cannot ring {who} because the number is not saved. Ask for the number, or ask them to ring and tell you the price and time."
    blocked = why_not(contact)
    if blocked:
        return f"You cannot ring {contact['name']} because {blocked}. Ask the caller to ring them and tell you the price and time."
    con.execute("UPDATE errands SET note = NULL WHERE id = ?", (e["id"],))
    due = next_slot(VENDOR_HOURS)
    if not open_call(con, e["id"], kind):
        add_call(con, kind, due, e["id"], contact_id=contact["id"])
    at = "now" if due <= rules.now() else due.strftime("on %A at %-I %p")
    return f"Say you will ring {contact['name']} {at}."


def ask_parent(con, e):
    """Queue the call that asks the parent about the day and time. False if they cannot be rung."""
    parent = parent_for(con, e)
    if why_not(parent):
        return False
    if not open_call(con, e["id"], "agree"):
        add_call(con, "agree", next_slot(FAMILY_HOURS), e["id"], person_id=parent["id"])
    return True


def need_child(con, e, note=None):
    """The errand is stuck until the child chooses, so ring them now and not in the summary."""
    con.execute("UPDATE errands SET note = ? WHERE id = ?", (note, e["id"]))
    if not open_call(con, e["id"], "decide"):
        add_call(con, "decide", next_slot(FAMILY_HOURS), e["id"], person_id=child_for(con, e)["id"])


def add_news(con, child, text, now=False):
    con.execute("INSERT INTO news (child_id, text, created) VALUES (?,?,?)", (child["id"], text, stamp(rules.now())))
    if now:
        add_call(con, "summary", next_slot(FAMILY_HOURS), person_id=child["id"])


def news_for(con, child_id):
    return [dict(r) for r in con.execute("SELECT * FROM news WHERE child_id = ? AND told = 0 ORDER BY id", (child_id,))]


def reminder_result(e):
    said = {"done": f"{e['person']} says this is done", "not_done": f"{e['person']} says this is not done",
            "unclear": f"{e['person']} was reminded, but did not give a clear answer",
            "not_reached": f"{e['person']} could not be reached by phone. Suggest they phone {e['person']}",
            "too_late": "The reminder call could not be made in time"}
    return f"{said[e['outcome']]}: {e['problem']}"


# What to say on a call we placed. Written by code, not by the model.
def purpose(con, call):
    text = purpose_of(con, call)
    return text + (" They are ringing you back after a missed call, so thank them for that first." if call.get("rang_back") else "")


def purpose_of(con, call):
    from . import service
    kind = call["kind"]
    if kind == "summary":
        return ("OUTGOING CALL with the summary. Tell them each item marked News, adding nothing. Then go through what needs their answer, one at a time. "
                "If they are busy, say they can ring this number any time.")
    e = service.get_errand(con, call["errand_id"])
    if kind == "decide":
        return f"OUTGOING CALL because errand {e['id']} needs their answer now. It is described below. Explain it in one sentence and ask."
    if kind == "agree":
        return f"OUTGOING CALL to ask if a visit suits them, errand {e['id']}, described below. If not, ask which day and time would suit."
    if kind.startswith("vendor"):
        return vendor_purpose(con, e, call)
    asker = one(con, "SELECT * FROM people WHERE id = ?", e["asked_by"])
    own = asker["id"] == call["person_id"]
    asked = "They asked for this reminder themselves." if own else f"Say {asker['name']} asked for this, and that you will let {asker['name']} know."
    if kind == "remind":
        return (f"OUTGOING CALL to remind them, errand {e['id']}: {e['problem']}. {asked} Remind them once, kindly. If they say it is already done, call "
                "update_errand done. If they refuse, call update_errand not_done. If they will do it soon, call nothing: say you will ring later to ask.")
    return (f"OUTGOING CALL to ask if this was done, errand {e['id']}: {e['problem']}. {asked} Ask one question: did they do it? "
            "Yes: call update_errand done. No or not yet: call update_errand not_done. Unclear: ask once more. Do not scold.")


def vendor_purpose(con, e, call):
    """Only what the job needs. Never the family's top price, health details, or who is at home."""
    from . import service
    kind = call["kind"]
    job = f"an appointment for {e['person'] or 'a family member'}" if e["type"] == "doctor" else e["problem"] or e["type"]
    if e["destination"]:
        job += f", to {e['destination']}"
    start = f"OUTGOING CALL to a vendor for Mr. Patil's family, errand {e['id']}: {job}. "
    if kind == "vendor_cancel":
        return start + "Say politely that the family does not need this any more, thank them, and end the call. Call no tool."
    if kind == "vendor_confirm":
        return (start + f"Say it is confirmed: {service.when(e['offer_day'], e['offer_time'])}" + (f", {service.rupees(e['offer_price'])}" if e["offer_price"] else "") +
                ". Ask if they will come, and wait. Their answer is lost unless you save it, so before any thanks or goodbye: yes: call update_errand approve. "
                "Cannot come: call update_errand reject. Another time: call update_errand quote with the price, day and time. Only then say goodbye.")
    wanted = service.when(e["day"], e["time"]) if e["day"] and e["day"] >= rules.now().date().isoformat() else ""
    end = ("When you have the price, day and time, call update_errand quote and follow the reply. If they cannot do the job, call update_errand reject. "
           "If they ask for the address, say the family will share it once it is confirmed.")
    if e["last_price"] and speech.spoke_before(con, call):
        cheaper = e["target"] and e["target"] < e["last_price"]
        return (start + f"You have already discussed this job with them. They wanted {service.rupees(e['last_price'])}, with parts and visit charge included. Do not explain the job again "
                "and do not ask for the price or what it includes again. " + (f"Ask if they can do it for {service.rupees(e['target'])}, unless that has just been asked. " if cheaper else "")
                + (f"Then ask if they can come {wanted}. " if wanted else "Then ask when they can come. ") + "Send all_included as true. " + end)
    return (start + (f"Ask if they can do it {wanted}. " if wanted else "Ask when they can do it. ") + "Ask for the full price with parts and visit charge. "
            + (f"The family hopes to pay {service.rupees(e['target'])}. " if e["target"] else "") + end)


def vendor_errand(con, contact_id):
    """The job this vendor may talk about: the call now ringing, or one they are ringing back about."""
    return one(con, "SELECT c.*, c.state = 'ringing' AS live FROM calls c JOIN errands e ON e.id = c.errand_id WHERE c.contact_id = ? AND (c.state = 'ringing' "
               "OR c.state IN ('waiting','gave_up') AND (c.kind = 'vendor_ask' AND e.state = 'calling_vendor' OR c.kind = 'vendor_confirm' AND e.state = 'booked' "
               "AND e.vendor_ok = 0)) ORDER BY live DESC, c.id DESC LIMIT 1", contact_id)


def on_the_line(con, who, call_id):
    """The call this person has just picked up, or the missed call they are ringing back about."""
    column = "contact_id" if who["role"] == "vendor" else "person_id"
    call = one(con, f"SELECT * FROM calls WHERE {column} = ? AND state = 'ringing' ORDER BY id LIMIT 1", who["id"])
    if not call:
        missed = con.execute(f"SELECT * FROM calls WHERE {column} = ? AND state = 'waiting' AND tries > 0 ORDER BY due, id", (who["id"],)).fetchall()
        call = next((dict(c) for c in missed if still_needed(con, dict(c))), None)
        if call:
            con.execute("UPDATE calls SET state = 'ringing', placed = ? WHERE id = ?", (stamp(rules.now()), call["id"]))
            call["rang_back"] = True
    if call:
        con.execute("UPDATE calls SET picked_up = 1, call_id = ? WHERE id = ?", (call_id, call["id"]))
    return call


# How a call ended
def person_hung_up(con, call_id):
    """Sarvam's end-of-call tool. This also settles a call where they rang us back, which has no result of its own."""
    call = one(con, "SELECT * FROM calls WHERE call_id = ? AND state = 'ringing'", call_id)
    if call:
        call_ended(con, call, True)


def close_reminder(con, errand_id, outcome):
    """No answer came from the parent, so code closes the reminder with the honest reason."""
    from . import service
    e = service.get_errand(con, errand_id)
    if e["outcome"] is None and e["state"] != "cancelled":
        service.finish_reminder(con, e, outcome, AGENT, None)


def call_ended(con, call, answered, busy=False):
    from . import service
    if call["state"] != "ringing":
        return
    kind = call["kind"]
    service.log(con, call["call_id"], "Kya Bola", "call_result", f"{kind} call {'answered' if answered else 'busy' if busy else 'not answered'}")
    wait = None
    if not answered and call["tries"] <= len(RETRY[kind]):
        wait = BUSY if busy else RETRY[kind][call["tries"] - 1]
    elif answered and nothing_settled(con, call) and call["again"] < len(CALL_AGAIN[kind]):
        wait = CALL_AGAIN[kind][call["again"]]
        con.execute("UPDATE calls SET again = again + 1, tries = 0 WHERE id = ?", (call["id"],))
    if wait:
        con.execute("UPDATE calls SET state = 'waiting', picked_up = 0, due = ? WHERE id = ?", (stamp(rules.now() + timedelta(minutes=wait)), call["id"]))
        return
    con.execute("UPDATE calls SET state = ? WHERE id = ?", ("finished" if answered else "gave_up", call["id"]))
    no_answer(con, call, answered)


def nothing_settled(con, call):
    """They picked up, but the step is exactly where it was."""
    from . import service
    if call["kind"] not in CALL_AGAIN or not still_needed(con, call):
        return False
    if call["kind"] == "decide":
        return True
    e = service.get_errand(con, call["errand_id"])
    return not e["note"] and not (call["kind"] == "vendor_ask" and e["offer_day"])


def no_answer(con, call, answered):
    """If the call ended without the answer we needed, move on honestly. If the answer was saved, this does nothing."""
    from . import service
    kind = call["kind"]
    if kind in ("summary", "decide"):
        return  # Still pending. The child hears it in the next summary, or when they ring in.
    e = service.get_errand(con, call["errand_id"])
    if kind == "vendor_cancel":
        if not answered:
            add_news(con, child_for(con, e), f"{e['contact']} could not be told that this is cancelled and may still come: {e['problem'] or e['type']}. Suggest ringing them", now=True)
        return
    how = "picked up, but no answer was saved" if answered else "could not be reached"
    if kind == "remind" and answered:
        if e["state"] == "booked":
            service.move_errand(con, e, "parent_informed", AGENT, call["call_id"])
            add_call(con, "check", rules.now() + timedelta(minutes=CHECK_AFTER), e["id"], person_id=call["person_id"])
    elif kind in ("remind", "check"):
        close_reminder(con, e["id"], "unclear" if answered else "not_reached")
    elif kind == "agree" and e["state"] == "waiting_for_parent":
        need_child(con, e, f"{parent_for(con, e)['name']} {how} about the time")
    elif kind == "vendor_ask" and e["state"] == "calling_vendor" and answered and e["offer_day"]:
        service.move_errand(con, e, "waiting_for_child", AGENT, call["call_id"])  # Their last price stands; the child decides.
        need_child(con, e)
    elif kind == "vendor_ask" and e["state"] == "calling_vendor" and not e["note"]:
        need_child(con, e, f"{e['contact']} {how}")
    elif kind == "vendor_confirm" and e["state"] == "booked" and not e["vendor_ok"]:
        need_child(con, e, f"{e['contact']} {how} when you rang to confirm")


def call_result(token, status):
    with db.connect() as con:
        call = one(con, "SELECT * FROM calls WHERE token = ?", token)
        if not call:
            return False
        call_ended(con, call, status == "connected", busy=status == "busy")
        return True


# The timer
def add_summaries(con):
    from . import service
    now = rules.now()
    if not SUMMARY_HOUR <= now.hour < FAMILY_HOURS[1]:
        return
    due = now.replace(hour=SUMMARY_HOUR, minute=0, second=0, microsecond=0)
    for row in con.execute("SELECT * FROM people WHERE role = 'child'").fetchall():
        child = dict(row)
        if one(con, "SELECT 1 FROM calls WHERE kind = 'summary' AND person_id = ? AND due = ?", child["id"], stamp(due)):
            continue
        if con.execute("SELECT 1 FROM calls WHERE kind = 'summary' AND person_id = ? AND placed >= ?", (child["id"], stamp(due))).fetchone():
            continue
        if news_for(con, child["id"]) or service.needs_answer(con, child):
            add_call(con, "summary", due, person_id=child["id"])


def still_needed(con, call):
    from . import service
    if call["kind"] == "summary":
        child = one(con, "SELECT * FROM people WHERE id = ?", call["person_id"])
        return bool(news_for(con, child["id"]) or service.needs_answer(con, child))
    e = service.get_errand(con, call["errand_id"])
    if call["kind"] == "decide":
        child = one(con, "SELECT * FROM people WHERE id = ?", call["person_id"])
        return any(item.startswith(f"Errand {e['id']}:") for item in service.needs_answer(con, child))
    return {"remind": e["state"] == "booked", "check": e["state"] == "parent_informed", "vendor_ask": e["state"] == "calling_vendor",
            "agree": e["state"] == "waiting_for_parent", "vendor_confirm": e["state"] == "booked" and not e["vendor_ok"],
            "vendor_cancel": e["state"] == "cancelled"}[call["kind"]]


def still_talking(con, errand_id):
    """Is someone still on the call that last changed this errand? Gives up after LOST_AFTER, in case the call's end was never reported."""
    last = one(con, "SELECT call_id, at FROM changes WHERE call_id IS NOT NULL AND (detail = ? OR detail LIKE ?) ORDER BY id DESC LIMIT 1", f"#{errand_id}", f"#{errand_id} %")
    return bool(last and last["at"] > stamp(rules.now() - timedelta(minutes=LOST_AFTER))
                and not one(con, "SELECT 1 FROM changes WHERE call_id = ? AND action IN ('call_ended', 'call_result')", last["call_id"]))


def too_late_for(con, call):
    """The offered time went by while we were still trying to reach someone. Ringing about it now makes no sense."""
    from . import service
    if call["kind"] not in ("agree", "vendor_confirm"):
        return False
    e = service.get_errand(con, call["errand_id"])
    return service.offer_passed(e)


def pick_due(con):
    """Tidy up, then claim at most one call to place now."""
    from . import service
    now = rules.now()
    for row in con.execute("SELECT * FROM calls WHERE state = 'ringing' AND placed < ?", (stamp(now - timedelta(minutes=LOST_AFTER)),)).fetchall():
        call_ended(con, dict(row), bool(row["picked_up"]))
    add_summaries(con)
    for row in con.execute("SELECT * FROM calls WHERE state = 'waiting' AND due <= ? ORDER BY due, id", (stamp(now),)).fetchall():
        call = dict(row)
        kind, vendor = call["kind"], call["contact_id"] is not None
        if not still_needed(con, call):
            con.execute("UPDATE calls SET state = 'not_needed' WHERE id = ?", (call["id"],))
            continue
        if too_late_for(con, call):
            con.execute("UPDATE calls SET state = 'gave_up' WHERE id = ?", (call["id"],))
            need_child(con, service.get_errand(con, call["errand_id"]), "The offered time passed before everyone could be reached")
            continue
        person = one(con, "SELECT * FROM contacts WHERE id = ?", call["contact_id"]) if vendor else one(con, "SELECT * FROM people WHERE id = ?", call["person_id"])
        late = kind == "remind" and now - datetime.fromisoformat(call["due"]) > timedelta(minutes=TOO_LATE)
        blocked = why_not(person) or ("too late" if late else None)
        if blocked:
            con.execute("UPDATE calls SET state = 'blocked' WHERE id = ?", (call["id"],))
            service.log(con, None, "Kya Bola", "call_not_made", f"{kind} call to {person['name']}: {blocked}")
            if kind == "remind":
                close_reminder(con, call["errand_id"], "too_late")
            else:
                no_answer(con, call, kind == "check")
            continue
        if kind not in ("remind", "check"):  # A retry or a late start may have drifted into the night.
            slot = next_slot(VENDOR_HOURS if vendor else FAMILY_HOURS, now)
            if slot > now:
                con.execute("UPDATE calls SET due = ? WHERE id = ?", (stamp(slot), call["id"]))
                continue
        if one(con, "SELECT 1 FROM calls WHERE state = 'ringing' AND (person_id = ? OR contact_id = ?)", call["person_id"], call["contact_id"]):
            continue
        if still_talking(con, call["errand_id"]):  # They may still change the price or time.
            continue
        con.execute("UPDATE calls SET state = 'ringing', tries = tries + 1, placed = ? WHERE id = ?", (stamp(now), call["id"]))
        service.log(con, None, "Kya Bola", "calling", f"{kind} call to {person['name']}")
        call["opening"], call["language"] = speech.opening(con, call, person)
        call["parent"] = person.get("role") == "parent"
        return call, person
    return None


def place(call, person):
    """Ask Sarvam to ring one person. True unless Sarvam clearly refused."""
    env = os.environ
    version = call["parent"] and env.get("SARVAM_PARENT_VERSION") or env["SARVAM_APP_VERSION"]  # Parents can have a slower voice.
    url = f"https://apps.sarvam.ai/api/outbounds/v1/orgs/{env['SARVAM_ORG_ID']}/workspaces/{env['SARVAM_WORKSPACE_ID']}/outbounds"
    body = {"app_config": {"app_id": env["SARVAM_APP_ID"], "app_version": int(version),
                           "connection_config": {"connection_id": env["SARVAM_CONNECTION_ID"], "agent_phone_number": env["AGENT_NUMBER"]},
                           "app_overrides": {"initial_bot_message": call["opening"], "initial_language_name": call["language"]}},
            "user_config": {"user_phone_number": person["phone"]},
            "webhook_config": {"url": f"{env['PUBLIC_URL'].rstrip('/')}/calls/{call['token']}"}}
    try:
        return httpx.post(url, json=body, headers={"X-API-Key": env["SARVAM_AGENTS_API_KEY"]}, timeout=20).status_code < 400
    except httpx.TimeoutException:
        return True  # It may be ringing. Never risk ringing twice; LOST_AFTER sorts it out.
    except httpx.HTTPError:
        return False


def line_is_up():
    """Can Sarvam reach this server? If not, the agent would ring people and know nothing."""
    try:
        return httpx.get(f"{os.environ['PUBLIC_URL'].rstrip('/')}/health", timeout=5).json() == {"ok": True}
    except (httpx.HTTPError, ValueError, KeyError):
        return False


def fetch_talks():
    """Copy finished conversations from Sarvam, for the dashboard and for the agent's memory."""
    env = os.environ
    if any(not env.get(s) for s in SETTINGS[:4]):
        return
    with db.connect() as con:
        lost = stamp(rules.now() - timedelta(minutes=LOST_AFTER))
        rows = con.execute("SELECT call_id, tries FROM talks WHERE lines IS NULL AND tries < 8 AND (ended = 1 OR started < ?) ORDER BY started LIMIT 5", (lost,)).fetchall()
    for row in rows:
        lines = get_talk(row["call_id"])
        with db.connect() as con:
            con.execute("UPDATE talks SET tries = tries + 1, lines = ? WHERE call_id = ?", (json.dumps(lines, ensure_ascii=False) if lines else None, row["call_id"]))


def get_talk(call_id):
    env = os.environ
    url = f"https://apps.sarvam.ai/api/analytics/v1/{env['SARVAM_ORG_ID']}/{env['SARVAM_WORKSPACE_ID']}/{env['SARVAM_APP_ID']}/transcripts/{call_id}"
    try:
        reply = httpx.get(url, headers={"X-API-Key": env["SARVAM_AGENTS_API_KEY"]}, timeout=10)
        return [{"who": "agent" if m["role"] == "assistant" else "them", "text": rules.clean(m["content"]) or ""} for m in reply.json()["messages"]]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def tick():
    """Place every call that is due. The database is not locked while Sarvam is being asked."""
    fetch_talks()
    if live():
        with db.connect() as con:
            add_summaries(con)
            due = one(con, "SELECT 1 FROM calls WHERE state = 'waiting' AND due <= ?", stamp(rules.now()))
        if due and not line_is_up():
            logging.getLogger("uvicorn.error").error("Calls are due, but PUBLIC_URL does not answer. Nobody will be rung until it does.")
            return
    while True:
        with db.connect() as con:
            picked = pick_due(con)
        if not picked:
            return
        if not place(*picked):
            call_result(picked[0]["token"], "failed")
