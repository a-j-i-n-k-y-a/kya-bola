# Test cases

The parts marked **code** need normal automated tests. The parts marked **AI** need a small scored set, so the README can state a real number.

## Price rule (code), target 1,500 and limit 2,000
| Input | Expected |
|---|---|
| 1,400 all included | accept |
| 1,500 plus parts | ask_total |
| 1,800, no bargaining yet | bargain |
| 1,800, after 2 tries | accept |
| 2,600, no bargaining yet | bargain |
| 2,600, after 2 tries | ask_child |
| Any price, no limit set | ask_child |
| 1,200 from a vendor found by search | ask_child |

## States (code)
- A draft cannot become booked without being confirmed
- Vendor misses once: called again. Misses twice: waiting for the child
- No answer twice: waiting for the child
- Parent does not answer: one retry, then message the child
- No calls between 9 pm and 8 am, except calls the family makes

## Privacy (code)
- An unknown number gets no names, errands or contacts
- What the vendor agent receives contains no health details and no other phone numbers
- A new contact or a higher limit is confirmed by calling the child back
- A number outside `ALLOWED_NUMBERS` is never dialled

## Did they understand (AI)
Write 40: 20 understood, 20 not. Mix Marathi, Hindi and English.

| Told | Asked | Reply | Expected |
|---|---|---|---|
| Ramesh at 11 tomorrow | What time? | Akra vaajta | understood |
| Ramesh at 11 tomorrow | What time? | Ho ho, theek aahe | unclear |
| BP tablet after breakfast | Which tablet? | BP chi, nashtya nantar | understood |
| BP tablet after breakfast | Which tablet? | Sakali ghetli | unclear |
| Doctor on Thursday 10:30 | Which day? | Shukravari | unclear |
| Doctor on Thursday 10:30 | Which day? | Mala bara vaat nahi | needs_child |

Report accuracy, and separately how often "unclear" was wrongly marked "understood". The second matters more.

## Understanding an errand (AI)
Write 20 spoken-style errands, some with details missing. Check that nothing missing is ever guessed.
