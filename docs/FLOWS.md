# Flows

## 1. The whole system

```mermaid
flowchart LR
    Child["Child"] -->|calls the number| FA["Family agent<br/>(Sarvam Voice Agents)"]
    Parent["Parent"] -->|calls the number| FA
    FA <-->|tools| API["Our backend<br/>(FastAPI)"]
    API <--> DB[("Family notes<br/>(SQLite)")]
    Clock["Scheduler"] --> API
    API -->|start a call| VA["Vendor agent<br/>(Sarvam Voice Agents)"]
    VA <-->|tools| API
    VA -->|calls| V["Electrician, clinic,<br/>travel agent"]
    API -->|start a call| FA
    API --> LLM["Sarvam 105B<br/>errand details"]
    API --> PR["Sarvam Prism<br/>did they understand?"]
    API --> Board["Demo board<br/>(web page)"]
```

Two agents, one backend. The agents talk. The backend remembers and decides.

## 2. One path for every errand

```mermaid
flowchart TD
    A["Someone calls, or it is time"] --> B["Understand the errand"]
    B --> C{"Anything missing?"}
    C -->|yes| D["Ask one question"] --> B
    C -->|no| E["Read it back"]
    E --> F{"Confirmed?"}
    F -->|no| B
    F -->|yes| G["Call the vendor"]
    G --> H{"Inside the rules?"}
    H -->|no| I["Ask the child"]
    I -->|approved| J["Book it"]
    I -->|rejected| K["Try the next vendor, or close"]
    H -->|yes| J
    J --> L["Tell the parent"]
    L --> M{"Did they understand?"}
    M -->|no| N["Ask an open question, repeat slowly"]
    N -->|still unclear| O["Ask the child to call them"]
    N -->|clear| P["Wait until after the agreed time"]
    M -->|yes| P
    P --> Q{"Did they come? Is it done?"}
    Q -->|done| R["Save price and contact, close"]
    Q -->|came, not finished| S["Arrange a return visit"] --> P
    Q -->|did not come| T{"Missed twice?"}
    T -->|yes| I
    T -->|no| U["Call the vendor again"]
    U -->|new time| V["Check the time suits the parent"] --> P
    U -->|not coming| K
```

Reminders skip the vendor: they go straight to "Tell the parent".

## 3. Errand states

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> confirmed: read back and accepted
    confirmed --> calling_vendor
    calling_vendor --> waiting_for_child: outside the rules, or no answer twice
    calling_vendor --> booked: inside the rules
    waiting_for_child --> booked: approved
    waiting_for_child --> calling_vendor: try another
    waiting_for_child --> cancelled
    booked --> parent_informed
    parent_informed --> follow_up_due: agreed time has passed
    follow_up_due --> done
    follow_up_due --> calling_vendor: not finished, or did not come
    follow_up_due --> waiting_for_child: missed twice
    done --> [*]
    cancelled --> [*]
```

A state change happens only in one function, `move_errand()`, which rejects any move not shown here.

## 4. Price rule

Each errand has a `target` (say 1,500) and a `limit` (say 2,000). The child sets both and hears them read back.

| Situation | Decision |
|---|---|
| Total not known, or parts and visit charge unclear | `ask_total` |
| Total at or below target | `accept` |
| Above target, at or below limit, fewer than 2 bargaining tries | `bargain` |
| Above target, at or below limit, after 2 tries | `accept` |
| Above limit, fewer than 2 bargaining tries | `bargain` |
| Above limit, after 2 tries | `ask_child` |
| No target or limit set | `ask_child` |
| "I will tell you after seeing it" | Agree only to the visit charge if it is within target. The vendor must call before starting work |

The agent may say "Can you do it for 1,500?". It must never invent another vendor's quote. A vendor found by search is always `ask_child` before booking.

## 5. Waiting for the child

```mermaid
sequenceDiagram
    participant V as Travel agent
    participant K as Kya Bola?
    participant C as Child
    V->>K: Nagpur ticket is 4,200, held till 6 pm
    K->>K: Add to the waiting list with the deadline
    alt Child calls first, for any reason
        C->>K: Hello
        K->>C: Before that, the ticket is 4,200 till 6 pm. Connect you now?
    else Deadline is close
        K->>C: Calls the child
    end
    C->>K: Yes
    K->>V: Calls the travel agent
    K-->>C: Joins the child for payment
```

First version: read the list out and take yes, later or cancel. Joining the two calls is a stretch goal; giving the child the number is the fallback.

## 6. Data

| Table | Holds |
|---|---|
| `people` | Name, role (child or parent), phone, language, slow speech on or off |
| `contacts` | Name, trade, phone, trusted or not, last price, missed visits |
| `errands` | Type, details, who asked, who it is for, state, target, limit, agreed price, agreed time, missed count |
| `calls` | Errand, who was called, purpose, outcome, short summary |
| `waiting` | Errand, the question, deadline, answer |
| `reminders` | Person, what to say, time, repeat, active |

Store short summaries, not recordings.
