"""Every use case in docs/USE_CASES.md, through the same web calls Sarvam makes. No AI, no phone."""
import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

os.environ["KYABOLA_DB"] = "/tmp/kyabola-import.db"
from kyabola import app as web, calls, db, rules  # noqa: E402

ROHAN, BABA, STRANGER = "+919000000001", "+919000000002", "+919000000009"


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setenv("KYABOLA_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("TOOLS_SECRET", "test")
    monkeypatch.setenv("TEST_CALLER", "Rohan")
    monkeypatch.setenv("PHONE_LIVE", "true")
    monkeypatch.setenv("LIVE_CALLS", "false")  # The real .env is loaded on import. Tests must never use its live settings.
    monkeypatch.setenv("SARVAM_AGENTS_API_KEY", "")
    monkeypatch.setenv("ALLOWED_NUMBERS", "")
    monkeypatch.setenv("BOARD_PASSWORD", "")
    monkeypatch.setenv("SARVAM_PARENT_VERSION", "")
    monkeypatch.setattr(calls, "get_talk", lambda call_id: None)
    monkeypatch.setattr(calls, "CHECK_AFTER", 45)
    db.setup()
    with db.connect() as con:
        con.execute("UPDATE people SET phone = ? WHERE name = 'Rohan'", (ROHAN,))
        con.execute("UPDATE people SET phone = ? WHERE name = 'Baba'", (BABA,))
    client = TestClient(web.app)

    def send(tool, caller=ROHAN, call_id="c1", **body):
        r = client.post(f"/tools/{tool}", json={"caller": caller, "call_id": call_id, **body}, headers={"Authorization": "Bearer test"})
        assert r.status_code == 200, r.text
        return r.json()
    send.client = client
    return send


def fan(call, **extra):
    e = call("save_errand", type="repair", problem="fan is broken", contact="Ramesh", day="tomorrow", time="14:00", target=1500, limit=2000, **extra)
    assert e["missing"] == []
    assert call("confirm_errand", errand_id=e["errand_id"], caller_words="हो, बरोबर")["state"] == "calling_vendor"
    return e["errand_id"]


def quote(call, id, amount, **extra):
    return call("update_errand", errand_id=id, action="quote", amount=amount, **{"all_included": True, "day": "tomorrow", "time": "14:30", **extra})


@pytest.mark.parametrize("amount,included,target,limit,tries,trusted,expected", [
    (1400, True, 1500, 2000, 0, True, "accept"), (1500, False, 1500, 2000, 0, True, "ask_total"),
    (1800, True, 1500, 2000, 0, True, "bargain"), (1800, True, 1500, 2000, 2, True, "accept"),
    (2600, True, 1500, 2000, 0, True, "bargain"), (2600, True, 1500, 2000, 2, True, "ask_child"),
    (900, True, None, None, 0, True, "ask_child"), (1200, True, 1500, 2000, 0, False, "ask_child")])
def test_price_rule(amount, included, target, limit, tries, trusted, expected):
    assert rules.price_decision(amount, included, target, limit, tries, trusted) == expected


def test_whole_fan_story(call):
    id = fan(call)
    assert quote(call, id, 1900)["decision"] == "bargain"
    assert quote(call, id, 1700)["decision"] == "bargain"
    done = quote(call, id, 1600)
    assert (done["decision"], done["state"]) == ("accept", "waiting_for_parent")
    assert "1,600" in call("load_caller", caller=BABA)["waiting"]
    assert call("update_errand", caller=BABA, errand_id=id, action="approve")["state"] == "booked"
    assert "phone their parent" in call("load_caller")["waiting"]
    assert call("update_errand", errand_id=id, action="told_parent")["state"] == "parent_informed"
    assert call("update_errand", caller=BABA, errand_id=id, action="done")["state"] == "done"


def test_missing_details_are_asked_not_guessed(call):
    e = call("save_errand", type="repair", problem="tap leaks", day="null", target="")
    assert e["missing"] == ["day"]
    assert call("confirm_errand", errand_id=e["errand_id"], caller_words="yes")["ok"] is False
    assert call("save_errand", errand_id=e["errand_id"], day="tomorrow")["missing"] == []


@pytest.mark.parametrize("words,clear", [("हो", True), ("haan theek hai", True), ("Yes, correct", True), ("हो, पण वेळ बदला", False),
                                         ("नाही", False), ("yes but at 3", False), ("hmm", False), ("", False), ("हाँ सही है", True)])
def test_clear_yes(words, clear):
    assert rules.is_clear_yes(words) is clear


def test_changing_a_draft_needs_a_new_yes_and_confirmed_is_locked(call):
    id = fan(call)
    assert call("save_errand", errand_id=id, limit=9000)["ok"] is False


def test_parent_cannot_set_price_or_approve_for_child(call):
    assert call("save_errand", caller=BABA, type="repair", problem="fan", day="tomorrow", limit=5000)["ok"] is False
    id = fan(call)
    for amount in (2600, 2600, 2600):
        last = quote(call, id, amount)
    assert last["state"] == "waiting_for_child"
    assert call("update_errand", caller=BABA, errand_id=id, action="approve")["ok"] is False
    assert call("update_errand", errand_id=id, action="approve")["state"] == "waiting_for_parent"
    assert call("update_errand", errand_id=id, action="approve")["ok"] is False


def test_nothing_is_booked_without_confirming(call):
    e = call("save_errand", type="repair", problem="fan", day="tomorrow")
    assert quote(call, e["errand_id"], 100)["ok"] is False
    assert call("update_errand", errand_id=e["errand_id"], action="done")["ok"] is False


def test_missed_twice_goes_to_the_child(call):
    id = fan(call)
    for expected in ("calling_vendor", "waiting_for_child"):
        quote(call, id, 1400)
        call("update_errand", caller=BABA, errand_id=id, action="approve")
        assert call("update_errand", caller=BABA, errand_id=id, action="did_not_come")["state"] == expected
    assert call("update_errand", errand_id=id, action="approve")["state"] == "calling_vendor"


def test_doctor_booked_by_parent_needs_child_when_no_price(call):
    e = call("save_errand", caller=BABA, type="doctor", person="Baba", contact="Dr. Kulkarni", day="tomorrow")
    call("confirm_errand", caller=BABA, errand_id=e["errand_id"], caller_words="ho")
    assert quote(call, e["errand_id"], 500)["state"] == "waiting_for_child"


def test_reminder_is_only_written_down(call):
    e = call("save_errand", type="reminder", person="Baba", problem="BP tablet", day="tomorrow", time="8:30")
    reply = call("confirm_errand", errand_id=e["errand_id"], caller_words="yes")
    assert reply["state"] == "booked" and "no reminder call will be made" in reply["say"]


def test_stranger_and_hidden_number_get_nothing(call):
    fan(call)
    for caller in (STRANGER, "", "anonymous"):
        seen = str([call("load_caller", caller=caller), call("list_errands", caller=caller), call("save_errand", caller=caller, type="other", problem="x")])
        assert not any(secret in seen for secret in ("Rohan", "Baba", "Ramesh", "fan"))


def test_wrong_secret_and_board_through_tunnel_are_refused(call):
    assert call.client.post("/tools/list_errands", json={}).status_code == 401
    assert call.client.get("/board.json", headers={"host": "x.trycloudflare.com"}).status_code == 404
    assert call.client.get("/board.json", headers={"host": "localhost:8000", "x-forwarded-for": "1.2.3.4"}).status_code == 404


def test_card_numbers_and_otps_are_never_stored(call):
    call("save_info", kind="message", text="my card is 4111 1111 1111 1111 and OTP is 482913", caller_words="yes")
    with db.connect() as con:
        text = con.execute("SELECT text FROM messages").fetchone()[0]
    assert "4111" not in text and "482913" not in text


def test_message_needs_consent_and_is_delivered_once(call):
    assert call("save_info", caller=BABA, kind="message", text="knee hurts", caller_words="nako")["ok"] is False
    assert call("save_info", caller=BABA, kind="message", text="Ask me about the garden", caller_words="ho sang")["ok"]
    assert "garden" in call("load_caller", call_id="c2")["messages"]
    assert "garden" in call("load_caller", call_id="c3")["messages"]
    call("end_call", call_id="c3")
    assert call("load_caller", call_id="c4")["messages"] == "none"


def test_parent_cannot_change_a_saved_contact(call):
    assert call("save_info", caller=BABA, kind="contact", name="ramesh", phone="9000000005")["ok"] is False
    assert call("save_info", kind="contact", name="Ramesh", phone="90000")["ok"] is False
    assert call("save_info", kind="contact", name="Ramesh", phone="90000 00005")["digits"] == "9 0 0 0 0, 0 0 0 0 5"


def test_dates(call):
    today = rules.now().date()
    assert rules.resolve_day("day after") == (today + timedelta(days=2)).isoformat()
    for bad in ("2020-01-01", "sometime"):
        with pytest.raises(rules.RuleError):
            rules.resolve_day(bad)


def test_garbled_values_get_a_polite_answer(call):
    assert "target" in call("save_errand", type="repair", target="cheap")["say"]


def test_a_refused_change_saves_nothing(call):
    call("save_errand", type="repair", problem="fan", day="someday")
    assert call("list_errands")["errands"] == []


def test_load_caller_hands_back_the_number_and_call_for_later_tools(call):
    reply = call("load_caller", caller=BABA, call_id="c9")
    assert call("list_errands", caller=reply["caller_ref"], call_id=reply["call_ref"])["ok"]
    assert call("load_caller", caller="{{user_identifier}}")["caller_ref"] == ""


def test_every_tool_reply_carries_the_whole_answer_for_the_agent(call):
    asks = call("save_errand", type="reminder", person="Aai", problem="walk")
    assert "Ask only for: day" in asks["reply"]
    assert call("confirm_errand", errand_id=99, caller_words="yes")["reply"].startswith("NOTHING WAS SAVED")
    assert call("confirm_errand", errand_id="abc", caller_words="yes")["reply"].startswith("NOTHING WAS SAVED")
    assert "reply" in call("list_errands")


def test_the_list_never_suggests_an_unbooked_visit_is_coming(call):
    fan(call)
    assert "NOT booked" in call("list_errands")["errands"][0]["status"]


def test_a_saved_reminder_is_not_news_to_tell_the_parent(call):
    e = call("save_errand", type="reminder", person="Aai", problem="walk", day="tomorrow", time="18:00")
    call("confirm_errand", errand_id=e["errand_id"], caller_words="हो बरोबर")
    listed = call("list_errands")
    assert listed["waiting"] == [] and "No reminder call" in listed["errands"][0]["status"]


def test_the_text_chat_tester_works_on_a_live_line_but_strangers_do_not(call, monkeypatch):
    monkeypatch.setenv("TEST_IDENTIFIER", "dev@example.com")
    ref = call("load_caller", caller="dev@example.com")["caller_ref"]
    assert call("list_errands", caller=ref)["ok"]
    for other in ("", "other@example.com", "{{caller_ref}}"):
        assert not call("list_errands", caller=other)["ok"]


def test_saving_an_appointment_never_implies_a_reminder_call(call):
    e = call("save_errand", type="doctor", person="Aai", problem="stomach pain", day="tomorrow", time="18:00")
    assert "No reminder call is set up" in call("confirm_errand", errand_id=e["errand_id"], caller_words="हो")["say"]
