# Kya Bola? - context for Claude Code

One phone number that handles errands for ageing parents. The agent makes the errand calls; the child keeps the family calls. Sarvam Year-End Hackathon 2026, track Call Family More, solo build.

**Deadline: submissions close at midnight at the end of 29 December 2026 IST. Aim to submit by 9 pm that day.**

Read before building:
- `docs/BUILD_PLAN.md` - what to build, in order, and what to cut
- `docs/FLOWS.md` - flow diagrams, errand states, price rule, data
- `docs/AGENTS.md` - the two phone agents, their tools and draft instructions
- `docs/SARVAM_NOTES.md` - Sarvam API facts, and what is still unverified
- `docs/TEST_CASES.md` - behaviour that must hold

## Working with me
- Explain code as a flow of numbered steps, not line by line. I read function names, not every line.
- Define technical words before using them.
- After fixing a bug, say what was wrong and what changed, as a short flow.
- Work on one milestone at a time. Show it running before starting the next.
- If a Sarvam detail is not in `docs/SARVAM_NOTES.md`, check docs.sarvam.ai. Do not guess endpoints or fields.

## Rules the code must follow
1. Plain code decides prices, approvals, deadlines and dates. The language model never does.
2. Nothing happens until the errand is read back and confirmed.
3. The agent never pays, and never handles card details, PINs, OTPs or ID numbers.
4. On calls the agent is Swati, speaking on behalf of the family. She need not say she is an AI at the start, but if anyone asks she says so, and she never claims to be a person.
5. Outside callers get only what the errand needs. Never health history, never that a parent is alone.
6. No medical advice. Not for emergencies.
7. `LIVE_CALLS` is false by default, and only `ALLOWED_NUMBERS` may be dialled. Never call a real clinic or business while testing.
8. This repo is public. No keys, real names, real phone numbers or recordings. Use the made-up Patil family.
9. No code or documents from my employer.

## Stack
Python 3.11+, FastAPI, SQLite, one HTML page for the demo board. Keep dependencies few. Tests with pytest.

## Commits
Commit at least once every day, 25 to 29 December; it counts for points. In the README, claim only what works.
