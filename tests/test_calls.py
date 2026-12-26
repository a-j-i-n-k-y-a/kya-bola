"""Reminder calls from start to finish. Sarvam is replaced by a list, so nothing real is dialled."""
from datetime import timedelta

import pytest
from test_use_cases import BABA, ROHAN, call  # noqa: F401

from kyabola import calls, db, rules


@pytest.fixture
def phone(call, monkeypatch):  # noqa: F811
    """A fake phone network and a clock we can move."""
    for name in calls.SETTINGS:
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("LIVE_CALLS", "true")
    monkeypatch.setenv("ALLOWED_NUMBERS", f"{ROHAN},{BABA}")
    start = rules.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)

    class Phone:
        rung, now, accept = [], start, True

        def later(self, **gap):
            self.now += timedelta(**gap)
            calls.tick()

        def result(self, status):
            assert call.client.post(f"/calls/{self.rung[-1][2]}", json={"status": status}).status_code == 200
    p = Phone()
    monkeypatch.setattr(rules, "now", lambda: p.now)

    def place(c, person):
        p.rung.append((c["kind"], person["name"], c["token"]))
        return p.accept
    monkeypatch.setattr(calls, "place", place)
    return p


def remind(call, problem="go for a walk", time="18:00", person="Baba", caller=ROHAN):  # noqa: F811
    e = call("save_errand", caller=caller, type="reminder", person=person, problem=problem, day="today", time=time)
    return e["errand_id"], call("confirm_errand", caller=caller, errand_id=e["errand_id"], caller_words="हो बरोबर")


def rung(phone):
    return [r[:2] for r in phone.rung]


def outcome(id):
    with db.connect() as con:
        return con.execute("SELECT outcome FROM errands WHERE id = ?", (id,)).fetchone()[0]


def test_remind_then_check_then_report(call, phone):  # noqa: F811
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
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("report", "Rohan")
    assert "Baba says this is done: go for a walk" in call("load_caller", call_id="r3")["waiting"]
    phone.result("connected")
    phone.later(hours=1)
    assert len(phone.rung) == 3


def test_several_reminders_make_one_report(call, phone):  # noqa: F811
    walk, _ = remind(call)
    pill, _ = remind(call, "take the evening tablet", "18:30")
    phone.later(hours=8)
    call("update_errand", caller=BABA, errand_id=walk, action="done")
    phone.result("connected")
    phone.later(minutes=10)
    assert "report" not in [k for k, _ in rung(phone)]
    phone.later(minutes=20)
    call("update_errand", caller=BABA, errand_id=pill, action="not_done")
    phone.result("connected")
    phone.later(minutes=1)
    assert [k for k, _ in rung(phone)].count("report") == 1
    news = call("load_caller")["waiting"]
    assert "done: go for a walk" in news and "not done: take the evening tablet" in news


def test_nobody_picks_up_and_the_child_is_told_the_truth(call, phone):  # noqa: F811
    id, _ = remind(call)
    phone.later(hours=8)
    phone.result("no_answer")
    phone.later(minutes=9)
    assert len(phone.rung) == 1
    for _ in range(2):
        phone.later(minutes=10)
        phone.result("no_answer")
    assert outcome(id) == "not_reached"
    phone.later(minutes=1)
    assert rung(phone)[-1] == ("report", "Rohan")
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
    phone.later(minutes=1)
    assert phone.rung == []


def test_a_night_result_is_reported_in_the_morning(call, phone):  # noqa: F811
    id, _ = remind(call, "take the night tablet", "21:30")
    phone.later(hours=11, minutes=30)
    call("update_errand", caller=BABA, errand_id=id, action="done")
    phone.result("connected")
    phone.later(minutes=5)
    assert len(phone.rung) == 1
    phone.later(hours=10, minutes=30)
    assert rung(phone)[-1] == ("report", "Rohan")


def test_a_lost_result_and_a_refused_call_do_not_ring_twice(call, phone):  # noqa: F811
    remind(call)
    phone.accept = False
    phone.later(hours=8)
    phone.later(minutes=5)
    assert len(phone.rung) == 1
    phone.accept = True
    phone.later(minutes=5)
    phone.later(minutes=14)
    assert len(phone.rung) == 2


def test_strangers_cannot_send_call_results(call, phone):  # noqa: F811
    assert call.client.post("/calls/guess", json={"status": "connected"}).status_code == 404
