# Kya Bola?

**One phone number for the family's errands. The agent makes the errand calls. You make the family calls.**

Built for the Sarvam Year-End Hackathon 2026. Track: Call Family More.

> Status: in development. You can ring one number, in Marathi, Hindi or English, and the agent saves, changes and looks up errands in a database. It rings back for reminders. It rings a vendor, bargains, asks you when the price is too high, and rings the vendor back. This has worked once from start to finish on real phones, with a friend playing the vendor. The daily summary is built but has not been tried on a real phone. Anything below that is not listed in [docs/USE_CASES.md](docs/USE_CASES.md) is planned.

## Try it

You need Python 3 and a Sarvam API key from Indus.

```
export SARVAM_API_KEY=your-key
python3 understand_errand.py "Fan is broken, ask Ramesh to come tomorrow 2 to 3 pm, try for 1500"
```

It prints the errand, lists anything it still needs to ask, and saves the spoken read-back as `readback.wav`. It uses Sarvam 105B and Bulbul.

![How it works](docs/sketch.png)

## The problem

Working children want to call their parents every day. Too much of that time goes into plumbers, clinics, medicines and schedules. Apps and forms don't help, because nobody wants to fill them in.

## How it works

1. You (or your parents) call one number and say what is needed, in Marathi, Hindi, English or a mix.
2. The agent reads the errand back. Nothing happens until you say yes.
3. It calls the plumber, clinic or chemist, asks about timing and price, and follows your price rule.
4. If the answer is outside your rule, it asks you first.
5. It calls your parent with the result and checks they understood. "Ho ho" is not enough.
6. Afterwards it asks whether the work was actually done.

## What it handles

| Who starts it | Example | Who the agent calls |
|---|---|---|
| A set time | "BP tablet, every morning at 8:30" | Parent, then checks they understood |
| The parent | "My knee hurts, book Dr. Kulkarni" | Usual clinic, then the parent and you |
| You, after a family call | "Baba said the fan is broken. Find an electrician near home, 2 to 3 pm" | Saved contacts first, then nearby electricians. You approve before it confirms |
| You | "Move the reminder to 9", "Save Ramesh's number" | Nobody. It updates its notes and reads them back |

These are one product. Every errand follows the same path: understand, read back, call, get approval if needed, tell the parent, follow up.

Later: medicine refills, lab reports, gas cylinder, rides to the clinic.

## The follow-up loop

An errand closes only when the parent says the work is done.

1. After the agreed time, the agent asks the parent: did the electrician come, and is it fixed?
2. **Came and fixed:** it asks what was charged, saves the price, closes the errand and tells you.
3. **Came but not fixed:** it asks what is left, then calls the electrician to arrange a return visit.
4. **Did not come:** it calls the electrician to ask if he is still coming.
   - **Coming later:** it asks the parent which times suit them, agrees one with the electrician, then confirms it with the parent.
   - **Not coming, or no answer after two tries:** it offers you the next electrician.
5. **Missed twice:** it stops chasing him, tells you, and notes it for next time.

If the parent does not answer, it tries once more later and then messages you. It does not call anyone at night.

The same loop works for doctor visits: did you go, and is there a next appointment to book?

## Travel

The agent does not book or pay for tickets itself. It calls the travel agent your family already uses.

1. You or your parent says: "Baba needs to go to Nagpur on the 12th."
2. The agent asks what is missing: return date, morning or evening, train or flight, any help needed at the station or airport.
3. It calls the travel agent, asks for two options, the full price, and how long the price holds.
4. It checks with the parent which timing suits them, and with you on the price.
5. When payment is needed, it connects the call to you. If you are busy, it goes on your waiting list with the deadline.
6. It asks the travel agent for the confirmation, adds the trip to your calendar, and reminds the parent the day before.

## Waiting for you

Anything that needs your decision goes on one short list. Whenever you call, for any reason, the agent mentions the urgent items first:

"Before that: Ramesh has the Nagpur ticket at Rs 4,200, and the price holds till 6 pm. Shall I connect you to him now?"

You can say yes, later, or cancel. If a deadline is close and you have not called, the agent calls you.

## Your calendar

- If you want to be at an appointment, it checks when you are free before agreeing a time with the clinic.
- It adds the appointment to your calendar with the address and what to carry.
- If the time changes, the calendar entry changes too, and your parent is told.

## The price rule

| Quote | What the agent does |
|---|---|
| Up to the target (say Rs 1,500) | Agrees |
| Between target and limit (say Rs 1,500 to 2,000) | Bargains, then agrees to the best price |
| Above the limit | Bargains. If it is still above, agrees to nothing and calls you |

It asks whether the price includes parts and the visit charge. It never invents a rival quote. It never pays anyone.

## Safety rules

- Says it is an AI assistant at the start of every call.
- Only registered numbers can give it errands. New contacts and higher limits are confirmed by calling the child back.
- Never shares OTPs, bank details or health history, and never says a parent is alone at home.
- Connects payment calls to the child. Never reads out or stores card details, UPI PINs or ID numbers.
- Warns you if a known contact suddenly gives new payment details.
- Gives no medical advice. Not for emergencies.
- Does not listen to private family calls.

## What it remembers

Family members and their numbers, usual doctor, trusted workers, past prices, reminders and open errands.

## Planned use of Sarvam

| Product | Job |
|---|---|
| Voice Agents | Takes and makes the phone calls |
| Sarvam 105B | Turns what you said into a clear errand |
| Sarvam Prism | Decides: is the errand complete, is the price within the rule, did the parent understand |
| Saaras | Writes down recorded replies for testing |
| Bulbul | Speaks the read-back and voices the test calls |

Finding electricians nearby needs a separate places search. The calendar is also a separate service. Neither is a Sarvam product.

## Tests to run

- No answer, busy, or wrong number
- "I'll come tomorrow" with no time given
- "I'll tell you the price after seeing it"
- Rs 1,500 plus parts
- The parent agrees but did not hear
- The parent says something different from the child
- Ramesh does not turn up, once and then twice
- Ramesh reschedules to a time that does not suit the parent
- The work is half done, or he charged more than agreed
- Two people named Ramesh
- The ticket price runs out before you answer
- You are busy when the travel agent wants payment
- The clinic only has times when you are not free
- An unknown caller asks for family details

All names and numbers in this repository are made up.

## Plan

Diagrams are in [docs/FLOWS.md](docs/FLOWS.md) and the build order is in [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md).
