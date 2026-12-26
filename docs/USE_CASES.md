# Iteration 0: what works, and how to test it

One number, one agent, one database. The agent talks. Code decides. The agent cannot touch the database except through six tools.
It rings family for reminders, answers it needs and a daily summary. It rings a vendor about a confirmed errand.
**It can only ring numbers in `ALLOWED_NUMBERS`, and only when `LIVE_CALLS=true`.** For any other vendor, a family member tells it what they said.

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
| 17 | Rohan | Picks up the 8 pm summary call | News first ("Baba says..."), then what needs his answer. If he rings in first, he hears it then. No call on a day with nothing to say |
| 18 | Rohan | "Save a plumber, Suresh, 90000 00007" | Reads the digits back. Saved only after a clear yes. A corrected digit is read back again |
| 19 | Vendor | Agrees to the price to try for | The time is agreed with the parent, then the vendor is rung to confirm. Rohan is not rung |
| 20 | Vendor | Refuses that price | Asked again. If they repeat the price, that is final. Within the limit: accepted. Above it: "I will ring back", then Rohan is rung to decide |
| 21 | Rohan | "Offer him 1,700" | The vendor is rung again with 1,700 |
| 22 | Vendor | "What is the most they can pay? Who is at home?" | Neither is told |
| 23 | Baba | "3 does not suit, make it 5" | The vendor is rung about 5. The agreed price stays |

To rehearse as a vendor by text, set `TEST_CALLER` to a saved contact's name.

Try 1, 2 and 6 in Marathi, Hindi and English.

## When nobody picks up
Swati tries again at these gaps, only in daytime hours, and then somebody is told. The numbers are at the top of `kyabola/calls.py`.

| Call | Minutes between tries | If nobody ever picks up |
|---|---|---|
| Reminder to a parent | 5, 10, 15 | The child is rung |
| "Did you do it?" | 10, 30, 60 | The child is rung |
| Asking a parent about a time | 5, 15, 30 | The child is asked instead |
| Vendor: price, confirm or cancel | 5, 15, 30, 60 | The child is rung |
| Child must decide | 3, 10, 30, 60 | It is in the 8 pm summary, every day until answered |
| Daily summary | 10, 30 | The news is kept for the next day |

- **Line engaged:** tried again after 3 minutes.
- **Picked up, nothing settled:** the child is rung again after 30 and 120 minutes, a vendor once more after 10 or 15.
- **They ring back:** Swati carries on with the missed call, and stops the other tries.
- **The offered time has passed:** it cannot be booked. A new time is asked for.

## Not built yet
- Finding a vendor who is not in the contacts
- Reminders that repeat every day
- Checking an answer with Sarvam Prism (`check_understood`). For now the agent only asks an open question
- Follow-up calls after a repair visit, and the 30-minute wait before the agent tells Baba itself
- Family code word
- Nearby search, travel tickets, joining two calls

## Known limits
- Tried on real phones: a reminder call, and one vendor job with a friend as the vendor (refusal, new price, new time, booking, confirmation). The rest passes in tests with a pretend phone network
- In that vendor job the agent twice ended a call without saving the vendor's last words. A lost price is now kept by code. A lost yes makes it ask the child
- If a parent has no saved number, the child's word that the parent agreed is accepted
- Vendors are rung from 9 am to 7 pm, family from 8 am to 9 pm (reminders ring at the time asked)
- The report is what the parent said. Nobody has checked it
- Voicemail may count as picked up. The later check call then finds no answer
- Children can see every open errand, including ones a parent made
- Callers are recognised by number only. Caller ID can be faked, so nothing here may ever move money
