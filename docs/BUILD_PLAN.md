# Build plan

Deadline: end of 29 December 2026 IST. Submit by 9 pm.

## The demo to aim for
A two-minute video of one real story, by phone, in Marathi:
1. Child calls: the fan is broken, ask Ramesh to come tomorrow, try for 1,500
2. The agent reads it back
3. It calls Ramesh (a friend), bargains, and agrees 1,600
4. It calls the parent, hears "ho ho", and asks again until it is clear
5. Next day it asks if the fan is fixed

Everything else is extra.

## Milestones

| # | When | Build | Done when |
|---|---|---|---|
| 0 | 25 Dec | Repo, plan, first script | Pushed |
| 1 | 26 Dec, first thing | Start KYC for a phone number. Check credits cover Voice Agents. Connect the Voice Agents MCP | KYC submitted |
| 2 | 26 Dec | Backend: tables, `move_errand()`, price rule, tool endpoints | Price and state tests pass |
| 3 | 26 Dec | Family agent in the browser test: take an errand and read it back | Works in Marathi |
| 4 | 27 Dec | Vendor agent with `submit_quote` | A friend plays Ramesh and the price rule holds |
| 5 | 27 Dec | Call the parent, `check_understood`, 40 test replies | Accuracy written in the README |
| 6 | 28 Dec | Follow-up loop and reminders | The missed-visit case works |
| 7 | 28 Dec | Demo board: a live page with the made-up family and a typed simulator | A stranger can try it with no phone |
| 8 | 28 Dec | Doctor appointment on the same path | A pretend clinic books a slot |
| 9 | 29 Dec, by 3 pm | Video, README, screenshots | A friend can follow the README |
| 10 | 29 Dec, by 9 pm | Final submission | Sent |

## Why there is a web page when the product is phone only
Judges need something to open. The page shows errands moving through their states and lets them type as the child, the parent or Ramesh. Families never need it.

## If KYC or credits block real calls
Use the browser test agent for the conversation and record that. The backend, rules and demo board do not change. Say clearly in the README that calls ran in the browser.

## Cut in this order if time runs short
1. Travel booking
2. Calendar
3. Finding nearby electricians by search
4. Joining the child to a live call
5. Doctor appointment

Never cut: the read-back, the price rule, the understanding check, the follow-up.

## Points worth keeping in mind
- Judges' review is 90% of the score, the leaderboard 10%
- Project questions: does it work, Sarvam depth, usefulness, originality, polish
- A commit on all 5 days, a live link, a demo video and a README with setup steps all earn points
- Up to 5 social posts a day count. Tag @SarvamAI and @SarvamForDevs, use #SarvamYearEndHackathon
