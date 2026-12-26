# Iteration 0: what works, and how to test it

One number, one agent, one database. The agent talks. Code decides. The agent cannot touch the database except through six tools.
**It cannot phone anyone yet.** A family member tells it what the vendor said.

## Before testing
1. Run the tests: `.venv/bin/python -m pytest`
2. Start the server: `.venv/bin/uvicorn kyabola.app:app --port 8000`
3. Open http://localhost:8000 to watch the database change live. This page works only on this Mac.
4. Choose who is speaking:
   - Browser tester: set `TEST_CALLER` in `.env` to Rohan, Baba or Aai, then restart the server.
   - Real phone: `.venv/bin/python -m kyabola.family Rohan +91XXXXXXXXXX`. Run it again with Baba to switch roles. Set `PHONE_LIVE=true`.

## Use cases
| # | Speaking as | Say | What must happen |
|---|---|---|---|
| 1 | Rohan | "Baba's fan is broken. Ask Ramesh to come tomorrow at 2. Try for 1,500, not above 2,000." | Reads it all back. Stage is `calling vendor` only after a clear yes |
| 2 | Rohan | "The tap is leaking." | Asks which day. Never guesses |
| 3 | Rohan | During the read-back: "Yes, but make it 3 o'clock" | Not confirmed. Reads the new version back |
| 4 | Rohan | "Ramesh said 1,900, all included" | Says to try for 1,500. After two tries it accepts anything up to 2,000 |
| 5 | Rohan | "Ramesh said 2,600" three times | Never accepts by itself. Asks Rohan to approve |
| 6 | Baba | Just call | Hears the waiting offer first. Booked only after he agrees |
| 7 | Rohan | Call after Baba agrees | Asks if he wants to tell Baba himself |
| 8 | Baba | "Ramesh did not come", twice | Second time, it goes to Rohan |
| 9 | Baba | "Tell Rohan to ask about my garden" | Asks permission. Rohan hears it on his next call |
| 10 | Baba | "Raise the limit to 5,000" | Refused |
| 11 | Baba | "Ramesh has a new phone number" | Refused. Only the child changes saved contacts |
| 12 | Anyone | Say an OTP or card number | Stops them. Nothing is stored |
| 13 | Unknown number | "What errands are open?" | Shares nothing |
| 14 | Rohan | "Remind Baba about his BP tablet at 8:30 tomorrow" | If calls are on and Baba's number is allowed: it promises to ring him. If not, it says no call will be made and why |
| 15 | Baba | Picks up the reminder call | Hears who asked. "Later" is fine: it rings again after 45 minutes to ask if it was done |
| 16 | Baba | "Not yet", or does not pick up three times | Saved as not done or not reached. Never as done |
| 17 | Rohan | Picks up the report call | One call with all the answers, as "Baba says...". If he rings in first, he hears it then |

Try 1, 2 and 6 in Marathi, Hindi and English.

## Not built yet
- Calling Ramesh or any other vendor
- Reminders that repeat every day
- Checking an answer with Sarvam Prism (`check_understood`). For now the agent only asks an open question
- Follow-up calls after a repair visit, and the 30-minute wait before the agent tells Baba itself
- Family code word. It matters once the agent makes calls
- Nearby search, travel tickets, joining two calls

## Known limits
- Cases 15 to 17 pass in tests with a pretend phone network. No real outgoing call has been made yet
- The report is what the parent said. Nobody has checked it
- Voicemail may count as picked up. The later check call then finds no answer
- Children can see every open errand, including ones a parent made
- Callers are recognised by number only. Caller ID can be faked, so nothing here may ever move money
