"""What the agent may do. Each function is one tool. Rules live in rules.py."""
from datetime import datetime, timedelta

from . import calls, rules, speech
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


def offer_passed(e):
    now = rules.now()
    return bool(e["offer_day"]) and (e["offer_day"], e["offer_time"] or "23:59") < (now.date().isoformat(), now.strftime("%H:%M"))


def needs_answer(con, who):
    """Errands that are stuck until this person answers."""
    items = []
    for row in con.execute("SELECT * FROM errands WHERE state NOT IN ('draft','done','not_done','cancelled') AND type != 'reminder' ORDER BY id"):
        e = dict(row)
        what = f"Errand {e['id']}: {e['problem'] or e['type']}."
        if offer_passed(e) and e["state"] in ("waiting_for_child", "waiting_for_parent"):
            if who["role"] == "child":
                items.append(f"{what} {offer(e)} was offered, but nobody agreed in time and that time has passed. NOT booked. Ask for a new day and time, "
                             "then call update_errand reject with them. Or cancel.")
            continue
        if who["role"] == "parent":
            if e["state"] == "waiting_for_parent":
                items.append(f"{what} Offered: {offer(e)}. NOT booked yet. Ask if this suits them. Yes: call update_errand approve. "
                             "No: ask which day and time suits, then call update_errand reject with that day and time.")
        elif e["state"] == "waiting_for_child" and e["missed"] >= 2:
            items.append(f"{what} They did not come twice. Ask whether to try again (approve) or cancel.")
        elif e["state"] == "waiting_for_child":
            asked = f" You already asked for {rupees(e['target'])} and they did not agree." if e["target"] and e["tries"] and e["offer_price"] > e["target"] else ""
            items.append(f"{what} Offered: {offer(e)}.{asked} NOT booked, so nobody is coming yet. Ask if they agree. Yes: call update_errand approve. "
                         "Another price or time to try: call update_errand reject with that amount, or day and time.")
        elif e["state"] == "waiting_for_parent" and calls.parent_out_of_reach(con, e):
            parent = calls.parent_for(con, e)["name"]
            items.append(f"{what} Offered: {offer(e)}. NOT booked. {e['note'] or parent + ' cannot be rung'}. Ask if {parent} has agreed to this time. "
                         "Only if they say yes, call update_errand approve.")
        elif e["note"]:
            items.append(f"{what} {e['note']}. Ask what to do: ring again (approve), try another price or time (reject with that amount, or day and time), or cancel.")
    return items


def waiting_for(con, who):
    items = needs_answer(con, who)
    if who["role"] == "child":
        for row in con.execute("SELECT * FROM errands WHERE state = 'booked' AND type != 'reminder' AND note IS NULL ORDER BY id"):
            e = dict(row)
            items.append(f"Errand {e['id']}: booked. {offer(e)}. Ask if they would like to phone their parent with the news themselves. "
                         "When they say they have told them, call update_errand told_parent.")
    return items


def remember(con, who, text, errand_id=None):
    earlier = speech.memory(con, who, errand_id)
    return f"{text} ||| {earlier}" if earlier else text


def start_talk(con, call_id, who, ours, errand_id):
    if call_id:
        con.execute("INSERT OR IGNORE INTO talks (call_id, started, name, role, kind, errand_id) VALUES (?,?,?,?,?,?)",
                    (call_id, rules.now().isoformat(timespec="seconds"), who["name"], who["role"], ours["kind"] if ours else "rang in", errand_id))


# 1. Call starts
def load_caller(con, who, call_id):
    if not who:
        return {"known": "no", "name": "", "role": "unknown", "language": "Marathi", "waiting": "",
                "messages": "", "say": "This number is not in the family. Share nothing. Take no errand. Say a family member must add this number."}
    ours = calls.on_the_line(con, who, call_id) if who else None
    if who and who["role"] == "vendor":
        job = ours or calls.vendor_errand(con, who["id"])
        log(con, call_id, who["name"], "call_answered" if ours else "call_started")
        start_talk(con, call_id, who, job if ours else None, job and job["errand_id"])
        return {"known": "yes", "name": who["name"], "role": "vendor", "language": speech.VENDOR_LANGUAGE, "messages": "none",
                "waiting": remember(con, who, calls.purpose(con, job), job["errand_id"]) if job else "nothing",
                "say": "" if job else "This is a vendor with no open job. Share nothing about the family. Say they will be rung if needed, and end the call."}
    rows = con.execute("SELECT m.id, m.text, p.name FROM messages m JOIN people p ON p.id = m.from_id "
                       "WHERE m.to_role = ? AND m.heard = 0 AND m.from_id != ? ORDER BY m.id", (who["role"], who["id"])).fetchall()
    for r in rows:
        con.execute("UPDATE messages SET heard_in = ? WHERE id = ?", (call_id, r["id"]))
    log(con, call_id, who["name"], "call_answered" if ours else "call_started")
    start_talk(con, call_id, who, ours, ours and ours["errand_id"])
    waiting = waiting_for(con, who)
    if not ours or ours["kind"] == "summary":  # News counts as told only once this call ends.
        news = calls.news_for(con, who["id"])
        waiting = ["News: " + n["text"] for n in news] + waiting
        con.executemany("UPDATE news SET heard_in = ? WHERE id = ?", [(call_id, n["id"]) for n in news])
    if ours:
        waiting.insert(0, calls.purpose(con, ours))
    return {"known": "yes", "name": who["name"], "role": who["role"], "language": who["language"],
            "waiting": remember(con, who, " | ".join(waiting) or "nothing"),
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
            "say": "Read all of read_back to the caller in their language, then ask if it is correct. Do not call confirm_errand until they answer."
                   + (f" Also say that after their yes, you will ring {e['contact']} about it." if will_ring(con, e) else "")}


def will_ring(con, e):
    contact = calls.contact_for(con, e)
    return bool(e["type"] != "reminder" and contact and not calls.why_not(contact))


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
        report = "" if person["id"] == who["id"] else f" You will ring {person['name']} again later to ask if it was done, and give the caller the answer in the daily summary call."
        return {"state": e["state"], "say": f"Say it is saved, and that you will ring {person['name']} on {when(e['day'], e['time'])}.{report}"}
    move_errand(con, e, "calling_vendor", who, call_id)
    return {"state": e["state"], "say": "Say it is saved. " + calls.ring_vendor(con, e) + " No reminder call is set up by this. If they asked you to ring a parent, "
            "save a separate errand of type reminder now, and do not promise that call before it is confirmed."}


# 4. See errands
STATUS = {  # The agent says these. A bare state name made it guess that someone was coming.
    "draft": "Not saved yet. The caller still has to complete or confirm it.",
    "confirmed": "Saved. Nobody has been called and nothing is booked.",
    "calling_vendor": "Saved, but NOT booked, so nobody is coming yet. The price and time are still needed.",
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
    if calls.open_call(con, e["id"], "vendor_ask"):
        return f"NOT booked yet. {e['contact']} will be rung about the price and time."
    return f"{STATUS[e['state']]} {e['note'] or ''}".strip()


def list_errands(con, who, call_id):
    rows = con.execute("SELECT * FROM errands WHERE state NOT IN ('done','not_done','cancelled') ORDER BY id DESC LIMIT 8").fetchall()
    return {"errands": [{"errand_id": r["id"], "status": status(con, dict(r)), "details": describe(dict(r)), "offer": offer(dict(r)) if r["offer_day"] else ""} for r in rows],
            "waiting": waiting_for(con, who), "say": "Say the status of each errand you mention. Never say anyone is coming unless it is booked." if rows else "There are no open errands."}


def go_book(con, e, who, call_id):
    move_errand(con, e, "booked", who, call_id)
    set_fields(con, e["id"], note=None, vendor_ok=int(who["role"] == "vendor"),
               tell_by=(rules.now() + timedelta(minutes=rules.TELL_MINUTES)).isoformat(timespec="minutes"))
    contact = calls.contact_for(con, e)
    if who["role"] != "vendor" and contact and not calls.why_not(contact):
        calls.ring_vendor(con, e, "vendor_confirm")
    elif who["role"] != "child":
        calls.add_news(con, calls.child_for(con, e), f"Booked for {e['problem'] or e['type']}: {offer(e)}")


def after_price_ok(con, e, who, call_id):
    if e["type"] in rules.PARENT_MUST_AGREE and who["role"] != "parent":
        move_errand(con, e, "waiting_for_parent", who, call_id)
        parent = calls.parent_for(con, e)["name"]
        if calls.ask_parent(con, e):
            return f"The price is fine. It is not booked yet: say you will ring {parent} to ask if the day and time suit."
        if who["role"] == "vendor":
            calls.need_child(con, e)
            return ""
        return (f"The price is fine. It is not booked yet: the parent must agree to the day and time. Suggest the caller phones {parent}, or they can call this number."
                + (f" If the caller says {parent} has already agreed, call update_errand approve." if calls.parent_out_of_reach(con, e) else ""))
    go_book(con, e, who, call_id)
    return "It is booked. Say the day, time and price. Ask the caller which day it is, to check they understood."


def try_again(con, e, who, call_id, amount, day, time):
    """Ask the vendor again, with a new price or time if one was given."""
    if amount and who["role"] != "child":
        raise RuleError("Only the child sets the price.")
    new = {"day": rules.resolve_day(day) if day else e["day"], "time": rules.resolve_time(time) if time else e["time"]}
    if day or time:
        rules.check_not_past(new["day"], new["time"])
    if amount:
        new.update(target=amount, price_limit=amount)
    if e["state"] == "calling_vendor" and calls.open_call(con, e["id"], "vendor_ask") and all(e[k] == v for k, v in new.items()):
        return "This is already saved. Do not send it again. Say you will ring them, and ask if there is anything else."
    if amount:
        pass
    elif e["offer_price"] and e["price_approved"]:  # The price was settled; only the time is changing.
        new.update(target=e["offer_price"], price_limit=e["offer_price"])
    if e["state"] != "calling_vendor":
        move_errand(con, e, "calling_vendor", who, call_id)
    set_fields(con, e["id"], tries=0, missed=0, vendor_ok=0, price_approved=0, note=None, offer_price=None, offer_day=None, offer_time=None, **new)
    return calls.ring_vendor(con, get_errand(con, e["id"]))


def vendor_answer(con, who, call_id, errand_id, action, amount, all_included, day, time):
    """A vendor may only answer about the job we rang about. Nothing here may tell them the family's top price."""
    job = calls.vendor_errand(con, who["id"])
    if not job or job["errand_id"] != errand_id:
        raise RuleError("This vendor can only answer about the job you rang about.")
    e = get_errand(con, errand_id)
    bye = "Say this aloud and thank them. Do not end the call in this turn: wait for their reply, then end it."
    if e["state"] == "booked" and action == "approve":
        set_fields(con, e["id"], vendor_ok=1, note=None)
        calls.add_news(con, calls.child_for(con, e), f"Booked, and {who['name']} has confirmed: {e['problem'] or e['type']}, {offer(e)}")
        say = "It is confirmed. " + bye
    elif action == "reject" and e["state"] in ("booked", "calling_vendor"):
        was = e["state"]
        if was == "booked":
            move_errand(con, e, "calling_vendor", who, call_id)
        calls.need_child(con, e, f"{who['name']} cannot come after all, and the parent still expects them" if was == "booked" else f"{who['name']} cannot do this job")
        say = "Say that is all right. " + bye
    elif action == "quote" and e["state"] in ("booked", "calling_vendor"):
        firm = amount and amount == e["last_price"]  # Asked for less and repeated the same price, now or on an earlier call: that is their answer.
        set_fields(con, e["id"], last_price=amount or e["last_price"])
        decision = rules.price_decision(amount, all_included, e["target"], e["price_limit"], rules.BARGAIN_TRIES if firm else e["tries"], bool(who["trusted"]))
        if decision == "ask_total":
            raise RuleError("Ask for the full price including parts and visit charge.")
        if decision == "bargain":
            set_fields(con, e["id"], tries=e["tries"] + 1)
            if day and time and e["state"] == "calling_vendor":  # Kept in case the call ends before the final answer is sent.
                set_fields(con, e["id"], offer_price=amount, offer_day=rules.resolve_day(day), offer_time=rules.resolve_time(time))
            log(con, call_id, who["name"], "quote", f"#{e['id']} {amount} -> bargain")
            return {"say": f"Ask politely if they can do it for {rupees(e['target'])}. Do not argue or invent other offers. "
                           "As soon as they answer, call update_errand quote with the price they say, even if it has not changed. "
                           "Nothing is agreed yet: never say it is final, done or booked, and never say you are checking or confirming."}
        if not day or not time:
            raise RuleError("Ask which day and time they can come, then send the quote again.")
        day, time = rules.resolve_day(day), rules.resolve_time(time)
        rules.check_not_past(day, time)
        if e["state"] == "booked":
            move_errand(con, e, "calling_vendor", who, call_id)
        set_fields(con, e["id"], offer_price=amount, offer_day=day, offer_time=time, note=None, vendor_ok=0, price_approved=int(decision == "accept"))
        e = get_errand(con, errand_id)
        log(con, call_id, who["name"], "quote", f"#{e['id']} {amount} -> {decision}")
        if decision == "ask_child":
            move_errand(con, e, "waiting_for_child", who, call_id)
            calls.need_child(con, e)
            say = "Nothing is booked yet. Say you will check with the family and ring back in a few minutes. " + bye
        else:
            after_price_ok(con, e, who, call_id)
            say = ("It is booked. Say the day, time and price once. " if e["state"] == "booked" else
                   "Say the price is fine, and that you will ring back soon to confirm the time. It is not booked yet. ") + bye
    else:
        raise RuleError("Use quote for a price and time, approve if they confirm a booked visit, or reject if they cannot do it.")
    return {"say": say}


def finish_reminder(con, e, outcome, who, call_id):
    for step in ("parent_informed", "follow_up_due", "done" if outcome == "done" else "not_done"):
        if step != e["state"]:
            move_errand(con, e, step, who, call_id)
    set_fields(con, e["id"], outcome=outcome)
    asker = dict(con.execute("SELECT * FROM people WHERE id = ?", (e["asked_by"],)).fetchone())
    if asker["role"] == "child" and asker["name"] not in (e["person"], who["name"]):  # Their own reminder is no news to them.
        calls.add_news(con, asker, calls.reminder_result({**e, "outcome": outcome}), now=outcome == "not_reached")


# 5. Change an errand
def update_errand(con, who, call_id, errand_id, action, amount=None, all_included=False, day=None, time=None):
    if who["role"] == "vendor":
        return vendor_answer(con, who, call_id, errand_id, action, amount, all_included, day, time)
    e = get_errand(con, errand_id)
    child = who["role"] == "child"

    if e["type"] == "reminder" and action in ("done", "not_done"):
        if e["state"] not in ("booked", "parent_informed"):
            raise RuleError("This reminder is not open.")
        finish_reminder(con, e, action, who, call_id)
        say = "Thank them warmly. Do not ask again." if action == "done" else "Say that is all right. Do not scold or push."

    elif action == "cancel":
        was = e["state"]
        move_errand(con, e, "cancelled", who, call_id)
        say = "Say it is cancelled."
        contact = calls.contact_for(con, e)
        if was in ("waiting_for_child", "waiting_for_parent", "booked", "parent_informed") and e["type"] != "reminder" and contact and not calls.why_not(contact):
            calls.ring_vendor(con, e, "vendor_cancel")
            say += f" Say you will let {contact['name']} know."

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
        for_child = e["state"] == "waiting_for_child" or e["state"] == "waiting_for_parent" and calls.parent_out_of_reach(con, e)
        for_parent = e["state"] == "waiting_for_parent"
        stuck = child and bool(e["note"]) and e["state"] in ("calling_vendor", "booked")
        change = action == "reject" and bool(amount or day or time)
        if change and e["type"] != "reminder" and e["state"] in ("calling_vendor", "waiting_for_child", "waiting_for_parent", "booked", "parent_informed") \
                and (child or e["state"] != "waiting_for_child"):
            say = try_again(con, e, who, call_id, amount, day, time)
        elif stuck and action == "approve":
            say = calls.ring_vendor(con, e, "vendor_confirm" if e["state"] == "booked" else "vendor_ask")
        elif not (for_child or for_parent):
            raise RuleError("Nothing on this errand is waiting for an answer.")
        elif not (child and for_child or not child and for_parent):
            raise RuleError(f"Only the {'parent' if for_parent else 'child'} can answer this.")
        elif action == "approve" and offer_passed(e):
            raise RuleError("That time has already passed, so it cannot be booked. Ask for a new day and time, then call update_errand reject with them.")
        elif action == "reject":
            move_errand(con, e, "calling_vendor", who, call_id)
            set_fields(con, e["id"], tries=0, missed=0, offer_price=None, offer_day=None, offer_time=None, note=None)
            say = "Ask what day or price would suit, then call update_errand reject with it. Or the errand can be cancelled."
            if not child:
                calls.need_child(con, e, f"{who['name']} said the time does not suit")
        elif e["state"] == "waiting_for_child" and e["missed"] >= 2:
            say = try_again(con, e, who, call_id, None, None, None)
        elif e["state"] == "waiting_for_child":
            set_fields(con, e["id"], price_approved=1, note=None)
            say = after_price_ok(con, get_errand(con, e["id"]), who, call_id)
        else:
            go_book(con, e, who, call_id)
            say = "It is booked. " + ("Say the day and time." if child else "Ask which day and time it is, to check they understood. Do not accept only yes.")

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
            set_fields(con, e["id"], vendor_ok=0)
            if missed >= 2:
                calls.need_child(con, e)
                say = "They missed twice. The child must decide what to do."
            else:
                say = "Say the vendor needs to be asked for a new time. " + calls.ring_vendor(con, e)
    else:
        raise RuleError("Action must be quote, approve, reject, told_parent, done, not_done, did_not_come or cancel.")

    log(con, call_id, who["name"], action, f"#{e['id']}")
    return {"state": get_errand(con, errand_id)["state"], "say": say}


# 6. Save something: a contact, or a message for the family
def save_contact(con, who, call_id, name=None, trade=None, phone=None, caller_words=None):
    """A phone number is read back digit by digit and saved only after a clear yes."""
    heard = con.execute("SELECT * FROM unconfirmed WHERE person_id = ?", (who["id"],)).fetchone()
    number = rules.normal_phone(phone) if phone else None
    if phone and not number:
        raise RuleError("That phone number is not 10 digits. Ask for it again, slowly.")
    name = rules.clean(name) or (heard["name"] if heard else None)
    if not name:
        raise RuleError("Ask for the name.")
    child = who["role"] == "child"
    old = con.execute("SELECT * FROM contacts WHERE name = ?", (name,)).fetchone()
    if old and not child:
        raise RuleError("Only the child can change a saved contact. This protects the family from scams.")
    same = heard and heard["name"].lower() == name.lower() and number in (None, heard["phone"])
    if same and not caller_words and not number:
        raise RuleError("That number is not confirmed yet. Read it back and ask if it is right.")
    if same and caller_words and not rules.is_clear_yes(caller_words):
        con.execute("DELETE FROM unconfirmed WHERE person_id = ?", (who["id"],))
        raise RuleError("The number was not confirmed. Ask for the whole number again, slowly.")
    if number and not (same and caller_words):
        taken = con.execute("SELECT name FROM people WHERE phone = ? UNION SELECT name FROM contacts WHERE phone = ? AND name != ? COLLATE NOCASE", (number, number, name)).fetchone()
        if taken:
            raise RuleError(f"That number is already saved for {taken['name']}. Ask for the number again.")
        con.execute("INSERT OR REPLACE INTO unconfirmed (person_id, name, trade, phone) VALUES (?,?,?,?)", (who["id"], name, rules.clean(trade), number))
        digits = " ".join(number[3:8]) + ", " + " ".join(number[8:])
        return {"digits": digits, "say": f"NOT saved yet. Say {name}'s number back one digit at a time: {digits}. Ask if it is right and wait. "
                                         "Then call save_info again with the same name and phone, and their exact answer in caller_words."}
    if same:
        number, trade = heard["phone"], trade or heard["trade"]
        con.execute("DELETE FROM unconfirmed WHERE person_id = ?", (who["id"],))
    if old:
        con.execute("UPDATE contacts SET trade = COALESCE(?, trade), phone = COALESCE(?, phone), trusted = 1 WHERE id = ?",
                    (rules.clean(trade), number, old["id"]))
    else:
        con.execute("INSERT INTO contacts (name, trade, phone, trusted) VALUES (?,?,?,?)", (name, rules.clean(trade), number, int(child)))
    log(con, call_id, who["name"], "save_contact", name)
    say = f"{name} is saved." + ("" if child else " The child will be asked before any booking with them.")
    waiting = con.execute("SELECT * FROM errands WHERE contact = ? COLLATE NOCASE AND state = 'calling_vendor'", (name,)).fetchall() if number and child else []
    for e in waiting:
        say += f" For the open errand, {e['problem'] or e['type']}: " + calls.ring_vendor(con, dict(e))
    return {"say": say}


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
        con.execute("UPDATE news SET told = 1 WHERE heard_in = ?", (call_id,))
        con.execute("UPDATE talks SET ended = 1 WHERE call_id = ?", (call_id,))
        log(con, call_id, None, "call_ended")
        calls.person_hung_up(con, call_id)
    return {"ok": True}
