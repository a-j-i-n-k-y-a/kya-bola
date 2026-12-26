"""Every call the agent makes itself, from start to finish. Sarvam is replaced by a list, so nothing real is dialled."""
from datetime import date, timedelta

import pytest
from test_use_cases import BABA, ROHAN, STRANGER, call  # noqa: F401

from kyabola import calls, db, rules, speech


@pytest.fixture
def phone(call, monkeypatch):  # noqa: F811
    """A fake phone network and a clock we can move."""
    for name in calls.SETTINGS:
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("LIVE_CALLS", "true")
    monkeypatch.setenv("ALLOWED_NUMBERS", f"{ROHAN},{BABA}")
    start = rules.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)

    class Phone:
        rung, now, accept, up = [], start, True, True

        def later(self, hang_up=True, **gap):
            self.now += timedelta(**gap)
            if hang_up:  # "c1" is the call id the tests use for whoever rang in.
                call("end_call", call_id="c1")
            calls.tick()

        def result(self, status):
            assert call.client.post(f"/calls/{self.rung[-1][2]}", json={"status": status}).status_code == 200
    p = Phone()
    monkeypatch.setattr(rules, "now", lambda: p.now)

    def place(c, person):
        p.rung.append((c["kind"], person["name"], c["token"]))
        return p.accept
    monkeypatch.setattr(calls, "place", place)
    monkeypatch.setattr(calls, "line_is_up", lambda: p.up)
    return p


def remind(call, problem="go for a walk", time="18:00", person="Baba", caller=ROHAN):  # noqa: F811
    e = call("save_errand", caller=caller, type="reminder", person=person, problem=problem, day="today", time=time)
    return e["errand_id"], call("confirm_errand", caller=caller, errand_id=e["errand_id"], caller_words="हो बरोबर")


def rung(phone):
    return [r[:2] for r in phone.rung]


def nobody_picks_up(phone, minutes=200):
    """Let the phone ring out until Swati stops trying. Returns the minutes between tries."""
    kind, last, gaps = phone.rung[-1][0], 0, []
    phone.result("no_answer")
    for minute in range(1, minutes):
        before = len(phone.rung)
        phone.later(minutes=1)
        if len(phone.rung) > before:
            if phone.rung[-1][0] != kind:
                break
            gaps.append(minute - last)
            last = minute
            phone.result("no_answer")
    return gaps


def outcome(id):
    with db.connect() as con:
        return con.execute("SELECT outcome FROM errands WHERE id = ?", (id,)).fetchone()[0]


def test_remind_then_check_then_summary(call, phone):  # noqa: F811
    id, reply = remind(call)
    assert "ring Baba" in reply["say"]
    phone.later(hours=7, minutes=59)
    assert phone.rung == []
    phone.later(minutes=1)
    assert rung(phone) == [("remind", "Baba")]
    assert "go for a walk" in call("load_caller", caller=BABA, call_id="r1")["waiting"]
    phone.result("connected")
    phone.later(minutes=44)
    assert len(phone.rung) == 1
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("check", "Baba")
    assert "did they do it" in call("load_caller", caller=BABA, call_id="r2")["waiting"]
    assert call("update_errand", caller=BABA, errand_id=id, action="done")["state"] == "done"
    phone.result("connected")
    phone.later(minutes=74)
    assert len(phone.rung) == 2  # Good news waits for 8 pm.
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("summary", "Rohan")
    assert "Baba says this is done: go for a walk" in call("load_caller", call_id="r3")["waiting"]
    call("end_call", call_id="r3")
    phone.result("connected")
    phone.later(minutes=30)
    phone.later(hours=24)
    assert len(phone.rung) == 3  # Told once, and no call on a day with nothing to say.


def test_several_reminders_make_one_summary(call, phone):  # noqa: F811
    walk, _ = remind(call)
    pill, _ = remind(call, "take the evening tablet", "18:30")
    phone.later(hours=8)
    call("update_errand", caller=BABA, errand_id=walk, action="done")
    phone.result("connected")
    phone.later(minutes=30)
    call("update_errand", caller=BABA, errand_id=pill, action="not_done")
    phone.result("connected")
    phone.later(minutes=90)
    assert [k for k, _ in rung(phone)] == ["remind", "remind", "summary"]
    news = call("load_caller")["waiting"]
    assert "done: go for a walk" in news and "not done: take the evening tablet" in news


def test_nobody_picks_up_and_the_child_is_told_the_truth(call, phone):  # noqa: F811
    id, _ = remind(call)
    phone.later(hours=8)
    assert nobody_picks_up(phone) == [5, 10, 15]
    assert outcome(id) == "not_reached"
    assert rung(phone)[-1] == ("summary", "Rohan")  # An unreachable parent is worth a call now, not at 8 pm.
    assert "could not be reached" in call("load_caller")["waiting"]


def test_no_clear_answer_is_never_reported_as_done(call, phone):  # noqa: F811
    id, _ = remind(call)
    phone.later(hours=8)
    phone.result("connected")
    phone.later(minutes=45)
    phone.result("connected")
    assert outcome(id) == "unclear"


@pytest.mark.parametrize("setting,value", [("LIVE_CALLS", "false"), ("ALLOWED_NUMBERS", ROHAN)])
def test_nobody_is_rung_or_promised_a_call_when_not_allowed(call, phone, monkeypatch, setting, value):  # noqa: F811
    monkeypatch.setenv(setting, value)
    assert "no reminder call will be made" in remind(call)[1]["say"]
    phone.later(hours=8)
    assert phone.rung == []


def test_switching_calls_off_later_still_stops_them(call, phone, monkeypatch):  # noqa: F811
    remind(call)
    monkeypatch.setenv("LIVE_CALLS", "false")
    phone.later(hours=8)
    assert phone.rung == []


def test_cancelled_or_very_late_reminders_are_not_rung(call, phone):  # noqa: F811
    first, _ = remind(call)
    call("update_errand", errand_id=first, action="cancel")
    second, _ = remind(call, "drink water", "17:00")
    phone.later(hours=8)
    assert ("remind", "Baba") not in rung(phone) and outcome(second) == "too_late"


def test_a_parents_own_reminder_is_not_reported_to_the_child(call, phone):  # noqa: F811
    id, _ = remind(call, person="me", caller=BABA)
    phone.later(hours=8)
    call("update_errand", caller=BABA, errand_id=id, action="done")
    phone.result("connected")
    phone.later(hours=2)
    assert rung(phone) == [("remind", "Baba")] and call("load_caller")["waiting"] == "nothing"


def test_news_heard_by_ringing_in_is_not_repeated_by_a_call(call, phone):  # noqa: F811
    id, _ = remind(call)
    call("update_errand", caller=BABA, errand_id=id, action="done")
    assert "says this is done" in call("load_caller", call_id="in1")["waiting"]
    call("end_call", call_id="in1")
    phone.later(hours=10)
    assert phone.rung == []


def test_nobody_reached_at_night_waits_for_the_morning(call, phone):  # noqa: F811
    remind(call, "take the night tablet", "21:30")
    phone.later(hours=11, minutes=30)
    assert nobody_picks_up(phone, minutes=60) == [5, 10, 15]
    assert len(phone.rung) == 4
    phone.later(hours=9, minutes=31)
    assert rung(phone)[-1] == ("summary", "Rohan") and phone.now.hour == 8


def test_a_lost_result_and_a_refused_call_do_not_ring_twice(call, phone):  # noqa: F811
    remind(call)
    phone.accept = False
    phone.later(hours=8)
    phone.later(minutes=4)
    assert len(phone.rung) == 1
    phone.accept = True
    phone.later(minutes=1)
    phone.later(minutes=14)
    assert len(phone.rung) == 2


def test_nobody_is_rung_while_the_public_address_is_down(call, phone):  # noqa: F811
    remind(call)
    phone.up = False
    phone.later(hours=8)
    assert phone.rung == []
    phone.up = True
    phone.later(minutes=5)
    assert rung(phone) == [("remind", "Baba")]


def test_strangers_cannot_send_call_results(call, phone):  # noqa: F811
    assert call.client.post("/calls/guess", json={"status": "connected"}).status_code == 404


# Vendors
RAMESH = "+919000000005"


def save_number(call, words="हो बरोबर", name="Ramesh", phone="90000 00005", caller=ROHAN):  # noqa: F811
    call("save_info", caller=caller, kind="contact", name=name, trade="electrician", phone=phone)
    return call("save_info", caller=caller, kind="contact", name=name, phone=phone, caller_words=words)


def saved_phone(name="Ramesh"):
    with db.connect() as con:
        row = con.execute("SELECT phone FROM contacts WHERE name = ?", (name,)).fetchone()
        return row and row[0]


@pytest.fixture
def job(call, phone, monkeypatch):  # noqa: F811
    """Fan repair: try for 1,500, never above 1,600. Ramesh is being rung now."""
    monkeypatch.setenv("ALLOWED_NUMBERS", f"{ROHAN},{BABA},{RAMESH}")
    assert save_number(call)["ok"]
    e = call("save_errand", type="repair", problem="fan is broken", person="Baba", contact="Ramesh", day="tomorrow", time="14:00", target=1500, limit=1600)
    assert "you will ring Ramesh" in e["say"] and phone.rung == []
    assert "ring Ramesh now" in call("confirm_errand", errand_id=e["errand_id"], caller_words="हो")["say"]
    phone.later(seconds=15)
    assert rung(phone) == [("vendor_ask", "Ramesh")]
    return e["errand_id"]


def says(call, id, action, amount=None, **extra):  # noqa: F811
    return call("update_errand", caller=RAMESH, errand_id=id, action=action, amount=amount, all_included=True, **{"day": "tomorrow", "time": "15:00", **extra})


def state(id):
    with db.connect() as con:
        return con.execute("SELECT state FROM errands WHERE id = ?", (id,)).fetchone()[0]


def test_a_number_is_saved_only_after_a_clear_yes(call):  # noqa: F811
    first = call("save_info", kind="contact", name="Ramesh", phone="9000000005", caller_words="yes")
    assert "NOT saved" in first["say"] and saved_phone() is None
    assert call("save_info", kind="contact", name="Ramesh")["ok"] is False
    assert saved_phone() is None
    assert save_number(call, words="नाही, चुकलं")["ok"] is False and saved_phone() is None
    assert save_number(call)["ok"] and saved_phone() == RAMESH


def test_a_changed_digit_is_read_back_again(call):  # noqa: F811
    call("save_info", kind="contact", name="Ramesh", phone="9000000005")
    again = call("save_info", kind="contact", name="Ramesh", phone="9000000006", caller_words="yes")
    assert "0 0 0 0 6" in again["digits"] and saved_phone() is None


def test_a_family_number_cannot_become_a_vendor(call):  # noqa: F811
    assert call("save_info", kind="contact", name="Ramesh", phone=BABA)["ok"] is False


def test_vendor_agrees_and_it_is_booked_without_asking_the_child(call, phone, job):  # noqa: F811
    heard = call("load_caller", caller=RAMESH)
    assert heard["role"] == "vendor" and "1,500" in heard["waiting"] and "1,600" not in heard["waiting"]
    assert "1,500" in says(call, job, "quote", 1800)["say"]
    done = says(call, job, "quote", 1500)
    assert "ring back soon to confirm" in done["say"] and state(job) == "waiting_for_parent"
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("agree", "Baba")
    call("load_caller", caller=BABA)
    assert call("update_errand", caller=BABA, errand_id=job, action="approve")["state"] == "booked"
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("vendor_confirm", "Ramesh")
    assert "3:00 PM" in call("load_caller", caller=RAMESH)["waiting"]
    assert says(call, job, "approve")["ok"]
    phone.result("connected")
    phone.later(minutes=1)
    assert ("Rohan" not in [n for _, n in rung(phone)])
    phone.later(hours=10)
    assert rung(phone)[-1] == ("summary", "Rohan")
    assert "Ramesh has confirmed" in call("load_caller")["waiting"]


def test_vendor_refuses_so_the_child_is_asked_and_the_vendor_rung_back(call, phone, job):  # noqa: F811
    call("load_caller", caller=RAMESH)
    says(call, job, "quote", 1800)
    last = says(call, job, "quote", 1800)
    assert "ring back in a few minutes" in last["say"] and "1,600" not in last["say"] and state(job) == "waiting_for_child"
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("decide", "Rohan")
    waiting = call("load_caller")["waiting"]
    assert "needs their answer now" in waiting and "1,800" in waiting
    assert call("update_errand", errand_id=job, action="approve")["state"] == "waiting_for_parent"
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("agree", "Baba")
    call("load_caller", caller=BABA)
    call("update_errand", caller=BABA, errand_id=job, action="approve")
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("vendor_confirm", "Ramesh")


def test_child_names_a_new_price_and_the_vendor_is_asked_again(call, phone, job):  # noqa: F811
    call("load_caller", caller=RAMESH)
    for _ in range(2):
        says(call, job, "quote", 1800)
    phone.result("connected")
    phone.later(minutes=1)
    call("load_caller")
    assert "ring Ramesh now" in call("update_errand", errand_id=job, action="reject", amount=1700)["say"]
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("vendor_ask", "Ramesh") and "1,700" in call("load_caller", caller=RAMESH)["waiting"]


def test_parent_wants_another_time_and_the_agreed_price_is_kept(call, phone, job):  # noqa: F811
    call("load_caller", caller=RAMESH)
    says(call, job, "quote", 1500)
    phone.result("connected")
    phone.later(minutes=1)
    call("load_caller", caller=BABA)
    assert call("update_errand", caller=BABA, errand_id=job, action="reject", day="tomorrow", time="17:00")["state"] == "calling_vendor"
    phone.result("connected")
    phone.later(minutes=1)
    waiting = call("load_caller", caller=RAMESH)["waiting"]
    assert "5:00 PM" in waiting and "1,500" in waiting


def test_parent_not_reached_so_the_child_is_rung(call, phone, job):  # noqa: F811
    call("load_caller", caller=RAMESH)
    says(call, job, "quote", 1500)
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("agree", "Baba") and nobody_picks_up(phone) == [5, 15, 30]
    assert rung(phone)[-1] == ("decide", "Rohan")
    assert "could not be reached" in call("load_caller")["waiting"]
    assert call("update_errand", errand_id=job, action="approve")["state"] == "booked"


def test_parent_without_a_number_still_gets_the_child_rung(call, phone, job):  # noqa: F811
    with db.connect() as con:
        con.execute("UPDATE people SET phone = NULL WHERE role = 'parent'")
    call("load_caller", caller=RAMESH)
    says(call, job, "quote", 1500)
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("decide", "Rohan") and "cannot be rung" in call("load_caller")["waiting"]


def test_vendor_does_not_pick_up(call, phone, job):  # noqa: F811
    assert nobody_picks_up(phone) == [5, 15, 30, 60]
    assert rung(phone)[-1] == ("decide", "Rohan") and "Ramesh could not be reached" in call("load_caller")["waiting"]
    assert "ring Ramesh now" in call("update_errand", errand_id=job, action="approve")["say"]  # "Try him again"


def test_vendor_cannot_see_or_change_anything_else(call, phone, job):  # noqa: F811
    other, _ = remind(call, "take the BP tablet")
    seen = call("load_caller", caller=RAMESH)["waiting"]
    assert not any(word in seen for word in ("tablet", "Baba", "Aai", "1,600"))
    assert says(call, other, "cancel")["ok"] is False
    assert says(call, job, "cancel")["ok"] is False
    for tool, body in (("list_errands", {}), ("save_errand", {"type": "other", "problem": "x"}), ("save_info", {"kind": "message", "text": "x", "caller_words": "yes"})):
        answer = call(tool, caller=RAMESH, **body)
        assert answer["ok"] is False and "tablet" not in str(answer)


def test_vendor_with_no_open_job_learns_nothing(call, phone, monkeypatch):  # noqa: F811
    save_number(call)
    remind(call)
    heard = call("load_caller", caller=RAMESH)
    assert heard["waiting"] == "nothing" and "Share nothing" in heard["say"]
    assert call("load_caller", caller=STRANGER)["known"] == "no"


def test_vendor_off_the_allowed_list_is_never_rung(call, phone):  # noqa: F811
    save_number(call)
    e = call("save_errand", type="repair", problem="fan is broken", contact="Ramesh", day="tomorrow", time="14:00")
    assert "cannot ring Ramesh" in call("confirm_errand", errand_id=e["errand_id"], caller_words="yes")["say"]
    phone.later(hours=1)
    assert phone.rung == []


def test_vendors_are_not_rung_at_night_and_a_cancelled_job_is_not_rung(call, phone, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ALLOWED_NUMBERS", f"{ROHAN},{RAMESH}")
    save_number(call)
    phone.now += timedelta(hours=10)
    ids = []
    for problem in ("fan is broken", "tap leaks"):
        e = call("save_errand", type="repair", problem=problem, contact="Ramesh", day="tomorrow", time="14:00")
        assert "at 9 AM" in call("confirm_errand", errand_id=e["errand_id"], caller_words="yes")["say"]
        ids.append(e["errand_id"])
    call("update_errand", errand_id=ids[0], action="cancel")
    phone.later(hours=12)
    assert phone.rung == []
    phone.later(hours=1)
    assert rung(phone) == [("vendor_ask", "Ramesh")] and "tap leaks" in call("load_caller", caller=RAMESH)["waiting"]


def test_the_first_version_of_the_database_is_upgraded(tmp_path, monkeypatch):
    monkeypatch.setenv("KYABOLA_DB", str(tmp_path / "old.db"))
    db.setup()
    with db.connect() as con:
        con.execute("DROP TABLE calls")
        con.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, kind TEXT, person_id INTEGER, errand_id INTEGER, due TEXT, state TEXT, tries INTEGER, "
                    "picked_up INTEGER, placed TEXT, call_id TEXT, token TEXT)")
        con.execute("INSERT INTO calls VALUES (1,'remind',2,NULL,'2026-12-26','finished',1,1,NULL,NULL,'t')")
    db.setup()
    db.setup()
    with db.connect() as con:
        assert dict(con.execute("SELECT * FROM calls").fetchone())["contact_id"] is None


def openings(phone, monkeypatch):
    said = []
    fake = calls.place
    monkeypatch.setattr(calls, "place", lambda c, person: said.append(c["opening"]) or fake(c, person))
    return said


def test_a_repeat_call_goes_straight_to_the_point(call, phone, monkeypatch, job):  # noqa: F811
    said = openings(phone, monkeypatch)
    call("load_caller", caller=RAMESH, call_id="v1")
    says(call, job, "quote", 2000)
    assert "ring back in a few minutes" in says(call, job, "quote", 2000)["say"]
    phone.result("connected")
    phone.later(minutes=1)
    call("update_errand", errand_id=job, action="reject", amount=1800)
    phone.result("connected")
    phone.later(minutes=1)
    assert "स्वाति" in said[-1] and "2000 रुपये बताए थे" in said[-1] and "1800" in said[-1]
    call("load_caller", caller=RAMESH, call_id="v2")
    assert "ring back in a few minutes" in says(call, job, "quote", 2000)["say"]  # Already asked in the first sentence, so once is enough.
    phone.result("connected")
    phone.later(minutes=1)
    call("update_errand", errand_id=job, action="approve")
    phone.result("connected")
    phone.later(minutes=1)
    assert "बाबा" in said[-1] and "Rohan" in said[-1] and "AI" not in said[-1]
    call("update_errand", caller=BABA, errand_id=job, action="approve")
    phone.result("connected")
    phone.later(minutes=1)
    assert "कल दोपहर 3 बजे" in said[-1] and "2000" in said[-1]


def test_every_kind_of_call_has_an_opening_in_every_language():
    kinds = {"remind", "check", "agree", "decide", "summary"}
    assert all(kinds <= set(words) for words in speech.FAMILY.values())


def test_memory_is_kept_per_person_and_per_job(call, phone, monkeypatch, job):  # noqa: F811
    for name in calls.SETTINGS:
        monkeypatch.setenv(name, "1")
    monkeypatch.setattr(calls, "get_talk", lambda id: [{"who": "agent", "text": "hello"}, {"who": "them", "text": f"words of {id}"}])
    call("load_caller", caller=RAMESH, call_id="20261227/v1")
    call("end_call", call_id="20261227/v1")
    call("load_caller", caller=BABA, call_id="20261227/b1")
    call("end_call", call_id="20261227/b1")
    phone.later(seconds=15)
    vendor = call("load_caller", caller=RAMESH, call_id="20261227/v2")["waiting"]
    assert "words of 20261227/v1" in vendor and "b1" not in vendor
    parent = call("load_caller", caller=BABA, call_id="20261227/b2")["waiting"]
    assert "words of 20261227/b1" in parent and "v1" not in parent
    assert "MEMORY" not in call("load_caller")["waiting"]
    with db.connect() as con:
        con.execute("UPDATE talks SET errand_id = 999 WHERE name = 'Ramesh'")
    assert "MEMORY" not in call("load_caller", caller=RAMESH, call_id="20261227/v3")["waiting"]


def test_parents_can_have_their_own_slower_version(monkeypatch):
    for name in calls.SETTINGS:
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("SARVAM_PARENT_VERSION", "7")
    sent = []
    monkeypatch.setattr(calls.httpx, "post", lambda url, json, **_: sent.append(json["app_config"]["app_version"]) or type("R", (), {"status_code": 200}))
    for parent in (True, False):
        calls.place({"parent": parent, "opening": "x", "language": "Marathi", "token": "t"}, {"phone": BABA})
    assert sent == [7, 1]


def test_the_board_needs_its_password_from_outside(call, monkeypatch):  # noqa: F811
    away = {"host": "example.org"}
    assert call.client.get("/board.json", headers=away).status_code == 404
    monkeypatch.setenv("BOARD_PASSWORD", "a-long-test-password")
    assert call.client.get("/board.json", headers=away).status_code == 401
    assert call.client.get("/board.json", headers=away, auth=("x", "wrong")).status_code == 401
    assert "talks" in call.client.get("/board.json", headers=away, auth=("x", "a-long-test-password")).json()


def test_a_vendor_is_rung_while_the_clock_keeps_moving(call, phone, monkeypatch):  # noqa: F811
    """A real clock never gives the same time twice. A frozen one once hid a call that was put off for ever."""
    monkeypatch.setenv("ALLOWED_NUMBERS", RAMESH)
    save_number(call)

    def moving():
        phone.now += timedelta(milliseconds=5)
        return phone.now
    monkeypatch.setattr(rules, "now", moving)
    e = call("save_errand", type="repair", problem="fan is broken", contact="Ramesh", day="tomorrow", time="14:00")
    assert "ring Ramesh now" in call("confirm_errand", errand_id=e["errand_id"], caller_words="yes")["say"]
    phone.later(seconds=15)
    assert rung(phone) == [("vendor_ask", "Ramesh")]


def test_call_ends_in_the_middle_of_bargaining_and_the_last_price_is_kept(call, phone, job):  # noqa: F811
    call("load_caller", caller=RAMESH)
    says(call, job, "quote", 2000)
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("decide", "Rohan") and state(job) == "waiting_for_child"
    assert "Rs 2,000" in call("load_caller")["waiting"]


def test_the_vendor_is_not_rung_while_the_child_is_still_talking(call, phone, job):  # noqa: F811
    call("load_caller", caller=RAMESH)
    for _ in range(2):
        says(call, job, "quote", 2000)
    phone.result("connected")
    phone.later(minutes=1)
    assert "already asked for Rs 1,500" in call("load_caller", call_id="d1")["waiting"]
    call("update_errand", call_id="d1", errand_id=job, action="reject", amount=1800, day="tomorrow", time="17:00")
    again = call("update_errand", call_id="d1", errand_id=job, action="reject", amount=1800, day="tomorrow", time="17:00")
    assert "already saved" in again["say"]
    phone.later(seconds=30)
    assert rung(phone)[-1] == ("decide", "Rohan")
    call("update_errand", call_id="d1", errand_id=job, action="reject", amount=1700)
    phone.result("connected")
    phone.later(seconds=15)
    assert rung(phone)[-1] == ("vendor_ask", "Ramesh")
    waiting = call("load_caller", caller=RAMESH)["waiting"]
    assert "1,700" in waiting and "5:00 PM" in waiting


@pytest.mark.parametrize("words,expected", [("Sunday 27 December", "2026-12-27"), ("27 dec 2026", "2026-12-27"), ("December 27th", "2026-12-27"), ("Sunday 3 January", "2027-01-03")])
def test_dates_as_our_own_texts_write_them(words, expected):
    assert rules.resolve_day(words, date(2026, 12, 26)) == expected


@pytest.mark.parametrize("words", ["Monday 27 December", "31 February", "20 December", "december"])
def test_wrong_dates_are_refused(words):
    with pytest.raises(rules.RuleError):
        rules.resolve_day(words, date(2026, 12, 26))


def refused_twice(call, phone, job):  # noqa: F811
    """Ramesh says 2,000 and holds firm, so Rohan is being rung to decide."""
    call("load_caller", caller=RAMESH, call_id="v1")
    says(call, job, "quote", 2000)
    says(call, job, "quote", 2000)
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("decide", "Rohan")


def test_an_engaged_line_is_tried_again_soon(call, phone, job):  # noqa: F811
    phone.result("busy")
    phone.later(minutes=2)
    assert len(phone.rung) == 1
    phone.later(minutes=1)
    assert rung(phone) == [("vendor_ask", "Ramesh")] * 2


def test_child_never_picks_up_then_hears_it_in_the_summary(call, phone, job):  # noqa: F811
    refused_twice(call, phone, job)
    assert nobody_picks_up(phone) == [3, 10, 30, 60]
    assert state(job) == "waiting_for_child"
    phone.later(hours=7)
    assert rung(phone)[-1] == ("summary", "Rohan") and "2,000" in call("load_caller")["waiting"]


def test_child_is_busy_so_is_rung_again_later_but_not_for_ever(call, phone, job):  # noqa: F811
    refused_twice(call, phone, job)
    for wait in (30, 120):
        call("load_caller", call_id="d1")
        phone.result("connected")
        before = len(phone.rung)
        phone.later(minutes=wait - 1)
        assert len(phone.rung) == before
        phone.later(minutes=1)
        assert len(phone.rung) == before + 1 and rung(phone)[-1] == ("decide", "Rohan")
    phone.result("connected")
    before = len(phone.rung)
    phone.later(hours=4)
    assert len(phone.rung) == before


def test_vendors_unsaved_yes_is_asked_for_once_more(call, phone, job):  # noqa: F811
    call("load_caller", caller=RAMESH, call_id="v1")
    says(call, job, "quote", 1500)
    phone.result("connected")
    phone.later(minutes=1)
    call("update_errand", caller=BABA, errand_id=job, action="approve")
    phone.result("connected")
    phone.later(minutes=1)
    phone.result("connected")
    phone.later(minutes=10)
    assert rung(phone)[-2:] == [("vendor_confirm", "Ramesh")] * 2
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("decide", "Rohan")


def test_ringing_back_after_a_missed_call_settles_it(call, phone):  # noqa: F811
    id, _ = remind(call)
    phone.later(hours=8)
    phone.result("no_answer")
    phone.later(minutes=2)
    heard = call("load_caller", caller=BABA, call_id="back")["waiting"]
    assert "go for a walk" in heard and "ringing you back" in heard
    call("update_errand", caller=BABA, call_id="back", errand_id=id, action="done")
    call("end_call", call_id="back")
    phone.later(minutes=30)
    assert outcome(id) == "done" and len(phone.rung) == 1


def test_a_vendor_who_cannot_be_told_it_is_off_is_reported_at_once(call, phone, job):  # noqa: F811
    refused_twice(call, phone, job)
    call("update_errand", errand_id=job, action="cancel")
    phone.result("connected")
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("vendor_cancel", "Ramesh") and nobody_picks_up(phone) == [5, 15, 30, 60]
    assert rung(phone)[-1] == ("summary", "Rohan") and "may still come" in call("load_caller")["waiting"]


def test_an_offer_whose_time_has_passed_cannot_be_booked(call, phone, job):  # noqa: F811
    refused_twice(call, phone, job)
    phone.result("no_answer")
    phone.now += timedelta(days=1, hours=8)
    assert "has passed" in call("load_caller")["waiting"]
    assert call("update_errand", errand_id=job, action="approve")["ok"] is False
    assert call("update_errand", errand_id=job, action="reject", day="tomorrow", time="11:00")["ok"]


def test_every_kind_of_call_has_a_schedule():
    assert set(calls.RETRY) == {"remind", "check", "agree", "vendor_ask", "vendor_confirm", "vendor_cancel", "decide", "summary"}
