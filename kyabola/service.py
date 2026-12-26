"""What the agent may do. Each function is one tool. Rules live in rules.py."""
from datetime import datetime, timedelta

from . import calls, rules
from .rules import RuleError

EDITABLE = ("problem", "person", "contact", "destination")


def rupees(n):
    return f"Rs {n:,}"


def log(con, call_id, who, action, detail=""):
    con.execute("INSERT INTO changes (at, call_id, who, action, detail) VALUES (?,?,?,?,?)",
                (rules.now().isoformat(timespec="seconds"), call_id, who, action, detail))


def get_errand(con, errand_id):
    row = con.execute("SELECT * FROM errands WHERE id = ?", (errand_id,)).fetchone()
    if not row:
        raise RuleError("No errand with that number. Call list_errands.")
    return dict(row)


def set_fields(con, errand_id, **fields):
    con.execute(f"UPDATE errands SET {', '.join(f + ' = ?' for f in fields)} WHERE id = ?", (*fields.values(), errand_id))


def move_errand(con, errand, new, who, call_id):
    """The only place an errand changes state."""
    rules.check_move(errand["state"], new)
    set_fields(con, errand["id"], state=new)
    log(con, call_id, who["name"], "move", f"#{errand['id']} {errand['state']} -> {new}")
    errand["state"] = new


def when(day, time):
    if not day:
        return ""
    spoken = datetime.fromisoformat(day).strftime("%A %-d %B")
    return spoken + (f" at {datetime.strptime(time, '%H:%M').strftime('%-I:%M %p')}" if time else "")


def describe(e):
    """The facts of an errand. The agent says these in the caller's language."""
    parts = [e["type"], e["problem"], e["person"] and f"for {e['person']}", e["destination"] and f"to {e['destination']}",
             e["contact"] and f"with {e['contact']}", when(e["day"], e["time"])]
    if e["target"] is not None:
        parts.append(f"try for {rupees(e['target'])}, never above {rupees(e['price_limit'])}")
    return ", ".join(p for p in parts if p)


def offer(e):
    bits = [e["contact"] or "the vendor", when(e["offer_day"], e["offer_time"]), e["offer_price"] and rupees(e["offer_price"])]
    return ", ".join(b for b in bits if b)


def waiting_for(con, who):
    items = []
    state = "waiting_for_child" if who["role"] == "child" else "waiting_for_parent"
    for row in con.execute("SELECT * FROM errands WHERE state = ? ORDER BY id", (state,)):
        e = dict(row)
        if who["role"] == "parent":
            items.append(f"Errand {e['id']}: {e['problem'] or e['type']}. Offered: {offer(e)}. NOT booked yet. Ask if this suits them, then call update_errand approve or reject.")
        elif e["missed"] >= 2:
            items.append(f"Errand {e['id']}: {e['problem'] or e['type']}. They did not come twice. Ask whether to try again (approve) or cancel.")
        else:
            items.append(f"Errand {e['id']}: {e['problem'] or e['type']}. Offered: {offer(e)}. NOT booked, so nobody is coming yet. Ask if they agree, then call update_errand approve or reject.")
    if who["role"] == "child":
        for row in con.execute("SELECT * FROM errands WHERE state = 'booked' AND type != 'reminder' ORDER BY id"):
            e = dict(row)
            items.append(f"Errand {e['id']}: booked. {offer(e)}. Ask if they would like to phone their parent with the news themselves. "
                         "When they say they have told them, call update_errand told_parent.")
    return items


# 1. Call starts
def load_caller(con, who, call_id):
    ours = calls.on_the_line(con, who["id"], call_id) if who else None
    if not who:
        return {"known": "no", "name": "", "role": "unknown", "language": "Marathi", "waiting": "",
                "messages": "", "say": "This number is not in the family. Share nothing. Take no errand. Say a family member must add this number."}
    rows = con.execute("SELECT m.id, m.text, p.name FROM messages m JOIN people p ON p.id = m.from_id "
                       "WHERE m.to_role = ? AND m.heard = 0 AND m.from_id != ? ORDER BY m.id", (who["role"], who["id"])).fetchall()
    for r in rows:
        con.execute("UPDATE messages SET heard_in = ? WHERE id = ?", (call_id, r["id"]))
    log(con, call_id, who["name"], "call_answered" if ours else "call_started")
    waiting = waiting_for(con, who)
    if ours:
        waiting.insert(0, calls.purpose(con, ours))
    else:  # They rang us first, so give them the news now. It counts once this call ends.
        for e in calls.results_for(con, who["id"]):
            waiting.append("News to tell them: " + calls.result_line(e))
            set_fields(con, e["id"], heard_in=call_id)
    return {"known": "yes", "name": who["name"], "role": who["role"], "language": who["language"],
            "waiting": " | ".join(waiting) or "nothing",
            "messages": " | ".join(f"From {r['name']}: {r['text']}" for r in rows) or "none", "say": ""}


# 2. Take or change an errand
def save_errand(con, who, call_id, errand_id=None, type=None, day=None, time=None, target=None, limit=None, **words):
    if errand_id:
        e = get_errand(con, errand_id)
        if e["state"] != "draft":
            raise RuleError("This errand is already confirmed. To change it, cancel it and take a new one.")
    else:
        if type not in rules.NEEDED:
            raise RuleError("Type must be repair, doctor, travel, reminder or other.")
        new = con.execute("INSERT INTO errands (type, asked_by, created) VALUES (?,?,?)",
                          (type, who["id"], rules.now().isoformat(timespec="seconds")))
        e = get_errand(con, new.lastrowid)
    changes = {k: rules.clean(v) for k, v in words.items() if k in EDITABLE and v}
    if type in rules.NEEDED:
        changes["type"] = type
    if day:
        changes["day"] = rules.resolve_day(day)
    if time:
        changes["time"] = rules.resolve_time(time)
    rules.check_not_past(changes.get("day", e["day"]), changes.get("time", e["time"]))
    if target is not None or limit is not None:
        if who["role"] != "child":
            raise RuleError("Only the child sets the price. Save the errand without a price.")
        low = target if target is not None else e["target"] if e["target"] is not None else limit
        high = limit if limit is not None else e["price_limit"] if e["price_limit"] is not None else low
        if low <= 0 or high < low:
            raise RuleError("The limit cannot be below the price to try for. Ask again.")
        changes.update(target=low, price_limit=high)
    if (type or e["type"]) == "reminder" and changes.get("person"):
        person = calls.find_person(con, changes["person"], who)
        if not person:
            raise RuleError("Reminders are only for this family. Ask who it is for: Baba, Aai, or the caller.")
        changes["person"] = person["name"]
    set_fields(con, e["id"], **changes, read_back=0)
    e = get_errand(con, e["id"])
    missing = rules.missing_fields(e)
    log(con, call_id, who["name"], "save_errand", f"#{e['id']} {describe(e)}")
    if missing:
        return {"errand_id": e["id"], "missing": missing, "say": f"Ask only for: {missing[0]}."}
    set_fields(con, e["id"], read_back=1)
    return {"errand_id": e["id"], "missing": [], "read_back": describe(e),
            "say": "Read all of read_back to the caller in their language, then ask if it is correct. Do not call confirm_errand until they answer."}


# 3. Confirm it
def confirm_errand(con, who, call_id, errand_id, caller_words):
    e = get_errand(con, errand_id)
    if e["state"] != "draft":
        return {"state": e["state"], "say": "This was already confirmed."}
    if rules.missing_fields(e) or not e["read_back"]:
        raise RuleError("Call save_errand and read the errand back first.")
    if not rules.is_clear_yes(caller_words):
        raise RuleError("That was not a clear yes. Ask what to change, or ask again.")
    move_errand(con, e, "confirmed", who, call_id)
    if e["type"] == "reminder":
        set_fields(con, e["id"], offer_day=e["day"], offer_time=e["time"])
        move_errand(con, e, "booked", who, call_id)
        person = calls.find_person(con, e["person"], who)
        blocked = calls.why_not(person)
        if blocked:
            return {"state": e["state"], "say": f"Say it is written down, but no reminder call will be made because {blocked}."}
        calls.schedule_reminder(con, e, person)
        report = "" if person["id"] == who["id"] else f" You will ring {person['name']} again later to ask if it was done, then ring the caller with the answer."
        return {"state": e["state"], "say": f"Say it is saved, and that you will ring {person['name']} on {when(e['day'], e['time'])}.{report}"}
    move_errand(con, e, "calling_vendor", who, call_id)
    return {"state": e["state"], "say": "Say it is written down. You cannot phone vendors yet. Ask them to call back with the price and time the vendor gives. "
            "No reminder call is set up by this. If they asked you to ring someone, save a separate errand of type reminder now, and do not promise the call before that is confirmed."}


# 4. See errands
STATUS = {  # The agent says these. A bare state name made it guess that someone was coming.
    "draft": "Not saved yet. The caller still has to complete or confirm it.",
    "confirmed": "Saved. Nobody has been called and nothing is booked.",
    "calling_vendor": "Saved, but NOT booked. Nobody has been called, so nobody is coming yet. The family must ask for the price and time.",
    "waiting_for_child": "NOT booked. The child must decide first.",
    "waiting_for_parent": "NOT booked. The parent must agree first.",
    "booked": "Booked.",
    "parent_informed": "Booked, and the parent knows.",
    "follow_up_due": "The visit time has passed. Ask how it went.",
}


def status(con, e):
    if e["type"] == "reminder" and e["state"] in ("booked", "parent_informed"):
        call = con.execute("SELECT kind FROM calls WHERE errand_id = ? AND state IN ('waiting','ringing')", (e["id"],)).fetchone()
        if not call:
            return "Written down. No reminder call will be made."
        return f"{e['person']} will be rung at that time." if call["kind"] == "remind" else f"{e['person']} was reminded, and will be asked later if it was done."
    return STATUS[e["state"]]


def list_errands(con, who, call_id):
    rows = con.execute("SELECT * FROM errands WHERE state NOT IN ('done','not_done','cancelled') ORDER BY id DESC LIMIT 8").fetchall()
    return {"errands": [{"errand_id": r["id"], "status": status(con, dict(r)), "details": describe(dict(r)), "offer": offer(dict(r)) if r["offer_day"] else ""} for r in rows],
            "waiting": waiting_for(con, who), "say": "Say the status of each errand you mention. Never say anyone is coming unless it is booked." if rows else "There are no open errands."}


def go_book(con, e, who, call_id):
    move_errand(con, e, "booked", who, call_id)
    set_fields(con, e["id"], tell_by=(rules.now() + timedelta(minutes=rules.TELL_MINUTES)).isoformat(timespec="minutes"))


def after_price_ok(con, e, who, call_id):
    if e["type"] in rules.PARENT_MUST_AGREE and who["role"] != "parent":
        move_errand(con, e, "waiting_for_parent", who, call_id)
        return "The price is fine. It is not booked yet: the parent must agree to the day and time. Suggest the caller phones them, or they can call this number."
    go_book(con, e, who, call_id)
    return "It is booked. Say the day, time and price. Ask the caller which day it is, to check they understood."


def finish_reminder(con, e, outcome, who, call_id):
    for step in ("parent_informed", "follow_up_due", "done" if outcome == "done" else "not_done"):
        if step != e["state"]:
            move_errand(con, e, step, who, call_id)
    # A reminder someone set for themselves is nobody else's news.
    own = con.execute("SELECT name FROM people WHERE id = ?", (e["asked_by"],)).fetchone()["name"] == e["person"]
    set_fields(con, e["id"], outcome=outcome, reported=int(own))


# 5. Change an errand
def update_errand(con, who, call_id, errand_id, action, amount=None, all_included=False, day=None, time=None):
    e = get_errand(con, errand_id)
    child = who["role"] == "child"

    if e["type"] == "reminder" and action in ("done", "not_done"):
        if e["state"] not in ("booked", "parent_informed"):
            raise RuleError("This reminder is not open.")
        finish_reminder(con, e, action, who, call_id)
        say = "Thank them warmly. Do not ask again." if action == "done" else "Say that is all right. Do not scold or push."

    elif action == "cancel":
        move_errand(con, e, "cancelled", who, call_id)
        say = "Say it is cancelled."

    elif action == "quote":
        if e["state"] != "calling_vendor":
            raise RuleError("A price can only be added after the errand is confirmed and before it is booked.")
        contact = con.execute("SELECT trusted FROM contacts WHERE name = ?", (e["contact"] or "",)).fetchone()
        decision = rules.price_decision(amount, all_included, e["target"], e["price_limit"], e["tries"], bool(contact and contact["trusted"]))
        log(con, call_id, who["name"], "quote", f"#{e['id']} {amount} -> {decision}")
        if decision == "ask_total":
            return {"decision": decision, "say": "Ask for the full price including parts and visit charge."}
        if decision == "bargain":
            set_fields(con, e["id"], tries=e["tries"] + 1)
            return {"decision": decision, "say": f"Too high for now. Ask them to try for {rupees(e['target'])} and tell you the new price."}
        if not day or not time:
            raise RuleError("Ask which day and time the vendor offered, then send the quote again.")
        day, time = rules.resolve_day(day), rules.resolve_time(time)
        rules.check_not_past(day, time)
        set_fields(con, e["id"], offer_price=amount, offer_day=day, offer_time=time)
        e = get_errand(con, errand_id)
        if decision == "ask_child":
            move_errand(con, e, "waiting_for_child", who, call_id)
            say = "This needs the child's approval." + (" Say the price and time and ask if they approve." if child else " Say you will ask them.")
        else:
            say = after_price_ok(con, e, who, call_id)
        return {"decision": decision, "state": e["state"], "offer": offer(e), "say": say}

    elif action in ("approve", "reject"):
        needed = {"waiting_for_child": "child", "waiting_for_parent": "parent"}.get(e["state"])
        if not needed:
            raise RuleError("Nothing on this errand is waiting for an answer.")
        if who["role"] != needed:
            raise RuleError(f"Only the {needed} can answer this.")
        if action == "reject" or e["missed"] >= 2 and child:
            move_errand(con, e, "calling_vendor", who, call_id)
            set_fields(con, e["id"], tries=0, missed=0, offer_price=None, offer_day=None, offer_time=None)
            say = "Ask what day or price would suit. The vendor has to be asked again, or the errand can be cancelled."
        elif child:
            say = after_price_ok(con, e, who, call_id)
        else:
            go_book(con, e, who, call_id)
            say = "It is booked. Ask which day and time it is, to check they understood. Do not accept only yes."

    elif action == "told_parent":
        if e["state"] != "booked":
            raise RuleError("Only a booked errand can be marked as told.")
        move_errand(con, e, "parent_informed", who, call_id)
        set_fields(con, e["id"], told_by=who["name"])
        say = "Thank them. Say nothing more about this errand."

    elif action in ("done", "not_done", "did_not_come"):
        if e["state"] == "booked":
            move_errand(con, e, "parent_informed", who, call_id)
        if e["state"] != "parent_informed":
            raise RuleError("This errand is not booked yet.")
        move_errand(con, e, "follow_up_due", who, call_id)
        if action == "done":
            move_errand(con, e, "done", who, call_id)
            paid = amount or e["offer_price"]
            con.execute("UPDATE contacts SET last_price = ? WHERE name = ?", (paid, e["contact"] or ""))
            say = "Say you are glad it is done."
        else:
            missed = e["missed"] + (action == "did_not_come")
            set_fields(con, e["id"], missed=missed, tries=0)
            move_errand(con, e, "waiting_for_child" if missed >= 2 else "calling_vendor", who, call_id)
            say = "They missed twice. The child must decide what to do." if missed >= 2 else "Say the vendor needs to be asked for a new time."
    else:
        raise RuleError("Action must be quote, approve, reject, told_parent, done, not_done, did_not_come or cancel.")

    log(con, call_id, who["name"], action, f"#{e['id']}")
    return {"state": get_errand(con, errand_id)["state"], "say": say}


# 6. Save something: a contact, or a message for the family
def save_contact(con, who, call_id, name, trade=None, phone=None):
    name = rules.clean(name)
    if not name:
        raise RuleError("Ask for the name.")
    number = rules.normal_phone(phone) if phone else None
    if phone and not number:
        raise RuleError("That phone number is not 10 digits. Ask for it again, slowly.")
    child = who["role"] == "child"
    old = con.execute("SELECT * FROM contacts WHERE name = ?", (name,)).fetchone()
    if old and not child:
        raise RuleError("Only the child can change a saved contact. This protects the family from scams.")
    if old:
        con.execute("UPDATE contacts SET trade = COALESCE(?, trade), phone = COALESCE(?, phone), trusted = 1 WHERE id = ?",
                    (rules.clean(trade), number, old["id"]))
    else:
        con.execute("INSERT INTO contacts (name, trade, phone, trusted) VALUES (?,?,?,?)", (name, rules.clean(trade), number, int(child)))
    log(con, call_id, who["name"], "save_contact", name)
    return {"say": f"{name} is saved." + ("" if child else " The child will be asked before any booking with them.")}


def save_message(con, who, call_id, text, caller_words):
    if not rules.is_clear_yes(caller_words):
        raise RuleError("Ask 'Shall I tell them this?' and save it only after a clear yes.")
    text = rules.clean(text)
    if not text:
        raise RuleError("Ask what to pass on.")
    to = "parent" if who["role"] == "child" else "child"
    con.execute("INSERT INTO messages (from_id, to_role, text, created) VALUES (?,?,?,?)",
                (who["id"], to, text, rules.now().isoformat(timespec="seconds")))
    log(con, call_id, who["name"], "save_message", f"for {to}")
    return {"say": "Say you will pass it on when they next call this number."}


def end_call(con, call_id):
    """A message counts as heard only once the call that read it out has ended."""
    if call_id:
        con.execute("UPDATE messages SET heard = 1 WHERE heard_in = ?", (call_id,))
        con.execute("UPDATE errands SET reported = 1 WHERE heard_in = ?", (call_id,))
        log(con, call_id, None, "call_ended")
    return {"ok": True}
