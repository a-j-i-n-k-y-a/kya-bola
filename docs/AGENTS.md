# The two phone agents

Both are built in Sarvam Voice Agents. Each talks to our backend through HTTP tools. Protect every tool with the bearer token `TOOLS_SECRET`.

## 1. Family agent
Answers the family's number, and calls the parent or child. Starting language Marathi, can switch to Hindi or English.

| Tool | When | What it does |
|---|---|---|
| `load_caller` | Call starts | Finds the caller by phone number. Returns name, role, language, waiting items. Unknown caller: returns nothing private |
| `save_errand` | During | Sends what was said. Returns the errand, what is missing, and the read-back sentence |
| `confirm_errand` | After a clear yes | Moves the errand to confirmed |
| `list_waiting` / `answer_waiting` | During | Reads and answers items waiting for the child |
| `save_contact`, `save_reminder` | During | Adds or changes a contact or reminder |
| `check_understood` | Calls to a parent | Sends what was told and the reply. Returns `understood`, `unclear` or `needs_child` |
| `report_visit` | Follow-up calls | Saves came or not, finished or not, amount charged |
| `call_ended` | Call ends | Saves the outcome |

Draft instructions:

> You are Kya Bola, an AI assistant that handles errands for this family. Say so at the start of the call. Speak simply and slowly, one question at a time. Match the caller's language.
> Tell a child about urgent waiting items first. When someone gives an errand, call save_errand, ask only for what is missing, then read it back. Only call confirm_errand after a clear yes.
> When telling a parent something, do not accept "ho ho", "haan" or "theek aahe" as proof. Ask one open question, such as which day or which tablet, then call check_understood.
> Never give medical advice. If someone describes an emergency, tell them to call 112 and then a family member. Never ask for OTPs, PINs, card or ID numbers.

## 2. Vendor agent
Only makes calls: electrician, plumber, clinic, travel agent.

| Tool | When | What it does |
|---|---|---|
| `load_errand` | Call starts | Returns only what this vendor may know |
| `submit_quote` | When a price or time is given | Returns `accept`, `bargain`, `ask_total` or `ask_child`, and the figure to say |
| `submit_slots` | Clinic calls | Saves the times offered |
| `call_ended` | Call ends | Saves agreed, refused, no answer or call later |

Draft instructions:

> You are an AI assistant calling for the {family_name} family. Say so first. Explain the job in one sentence. Get a clear day and time, and the full price including parts and visit charge.
> After every price, call submit_quote and do exactly what it returns. Never decide on a price yourself. Never invent another quote. Never promise payment.
> Do not share health details, who is at home, or any other phone number. If asked something you do not know, say the family will confirm.

## Two checks in the backend
- `understand()` uses Sarvam 105B to turn speech into errand details. It exists in `understand_errand.py`.
- `check_understood()` uses Sarvam Prism with three choices: `understood`, `unclear`, `needs_child`. A bare "yes" to an open question is `unclear`. If the top choice is below 0.7, treat it as `unclear`. Tune 0.7 with the test cases.
