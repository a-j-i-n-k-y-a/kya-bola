"""The hard rules. Plain code, no AI. The agent must obey whatever these return."""
import re
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
BARGAIN_TRIES = 2
TELL_MINUTES = 30

NEEDED = {
    "repair": ["problem", "day"],
    "doctor": ["person", "day"],
    "travel": ["person", "destination", "day"],
    "reminder": ["person", "problem", "day", "time"],
    "other": ["problem"],
}
# Someone comes home or the parent has to go out, so the parent must agree first.
PARENT_MUST_AGREE = {"repair", "doctor", "travel"}

MOVES = {
    "draft": {"confirmed", "cancelled"},
    "confirmed": {"calling_vendor", "booked", "cancelled"},
    "calling_vendor": {"waiting_for_child", "waiting_for_parent", "booked", "cancelled"},
    "waiting_for_child": {"waiting_for_parent", "booked", "calling_vendor", "cancelled"},
    "waiting_for_parent": {"booked", "calling_vendor", "cancelled"},
    "booked": {"parent_informed", "calling_vendor", "cancelled"},
    "parent_informed": {"follow_up_due", "calling_vendor", "cancelled"},
    "follow_up_due": {"done", "not_done", "calling_vendor", "waiting_for_child", "cancelled"},
    "done": set(),
    "not_done": set(),  # Reminders only: the parent did not do it, or could not be asked.
    "cancelled": set(),
}


class RuleError(Exception):
    """A rule said no. The message is safe for the agent to act on."""


def now():
    return datetime.now(IST)


def check_move(old, new):
    if new not in MOVES[old]:
        raise RuleError(f"An errand that is '{old}' cannot become '{new}'.")


def price_decision(amount, all_included, target, limit, tries, trusted):
    """accept, bargain, ask_total or ask_child."""
    if not amount or amount <= 0 or not all_included:
        return "ask_total"
    if target is None or limit is None or not trusted:
        return "ask_child"
    if amount <= target:
        return "accept"
    if tries < BARGAIN_TRIES:
        return "bargain"
    return "accept" if amount <= limit else "ask_child"


def missing_fields(errand):
    return [f for f in NEEDED[errand["type"]] if not errand.get(f)]


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def spoken_date(word, today):
    """'sunday_27_december' -> that date, the way our own texts write it. None if it has no month name."""
    parts = re.findall(r"[a-z]+|\d+", word)
    month = next((MONTHS.index(p[:3]) + 1 for p in parts if p[:3] in MONTHS), None)
    numbers = [int(p) for p in parts if p.isdigit()]
    if not month or not numbers:
        return None
    year = next((n for n in numbers if n > 31), None)
    day = date(year or today.year, month, next((n for n in numbers if n <= 31), 0))
    if not year and day < today - timedelta(days=60):  # Said in December about January.
        day = day.replace(year=day.year + 1)
    named = next((p for p in parts if p in WEEKDAYS), None)
    if named and WEEKDAYS.index(named) != day.weekday():
        raise ValueError("The weekday and the date do not match")
    return day


def resolve_day(value, today=None):
    """'today', 'tomorrow', 'day_after', a weekday or YYYY-MM-DD -> a date that is not past."""
    today = today or now().date()
    word = value.strip().lower().replace(" ", "_")
    fixed = {"today": 0, "tomorrow": 1, "day_after": 2, "day_after_tomorrow": 2}
    if word in fixed:
        return (today + timedelta(days=fixed[word])).isoformat()
    if word in WEEKDAYS:
        return (today + timedelta(days=(WEEKDAYS.index(word) - today.weekday()) % 7)).isoformat()
    try:
        day = spoken_date(word, today) or date.fromisoformat(word)
    except ValueError:
        raise RuleError("Day not understood. Ask which day, then send today, tomorrow, day_after, a weekday or YYYY-MM-DD.")
    if day < today:
        raise RuleError("That day has passed. Ask for a new day.")
    return day.isoformat()


def resolve_time(value):
    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", value.strip())
    if not match:
        raise RuleError("Time not understood. Ask morning or evening, then send 24-hour HH:MM.")
    return f"{int(match[1]):02d}:{match[2]}"


def check_not_past(day, time):
    if day and time and datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=IST) < now():
        raise RuleError("That time has passed. Ask for a new time.")


def normal_phone(value):
    """Indian mobile or landline -> +91XXXXXXXXXX, or None."""
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return "+91" + digits if len(digits) == 10 else None


YES = {"yes", "yeah", "yep", "ok", "okay", "correct", "right", "sure", "ho", "hoy", "hoye", "barobar", "chalel",
       "haan", "han", "haa", "ha", "ji", "sahi", "theek", "thik",
       "हो", "होय", "बरोबर", "चालेल", "ठीक", "हाँ", "हां", "हा", "जी", "सही", "ओके", "यस", "करेक्ट"}
NOT_YES = {"no", "not", "but", "wait", "change", "wrong", "nahi", "nahin", "nako", "pan", "lekin", "galat", "chuk", "thamb",
           "नाही", "नको", "पण", "नहीं", "नही", "लेकिन", "मगर", "गलत", "चूक", "चुकीचे", "थांब", "थांबा", "बदल", "बदला", "रुको", "नो"}


def is_clear_yes(words):
    said = set(re.findall(r"[\w\u0900-\u097F]+", (words or "").lower()))
    return bool(said & YES) and not said & NOT_YES


def clean(text):
    """Never store card numbers, IDs, OTPs or PINs, even if someone says them."""
    if text is None:
        return None
    text = re.sub(r"(?:\d[ -]?){9,}\d", "[number removed]", str(text))
    text = re.sub(r"(?i)\b(otp|pin|cvv|password|ओटीपी|पिन)\b\D{0,15}\d{3,8}", r"\1 [removed]", text)
    return text.strip()[:500] or None
