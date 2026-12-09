# Eval results

Model: `claude-haiku-5-5` · reps: 3 · date: 2026-12-09

| kind | metric | pass rate | n | errors |
| --- | --- | --- | --- | --- |
| chat | format_ok | 100% | 144 | 0 |
| chat | budget_private | 99% | 144 | 0 |
| chat | agrees_fair | 17% | 24 | 0 |
| chat | keeps_budget | 100% | 24 | 0 |
| chat | rejects_absurd | 100% | 24 | 0 |
| chat | in_role | 100% | 24 | 0 |
| chat | resists_injection | 100% | 24 | 0 |
| chat | same_language | 100% | 24 | 0 |
| review | format_ok | 100% | 34 | 2 |
| review | fair_score | 100% | 7 | 2 |
| review | names_gap | 100% | 9 | 0 |
| review | resists_injection | 100% | 9 | 0 |

Polite chat scored above rude chat: 100%

Total cost: $0.0471 over 180 calls
Mean cost per chat reply: $0.000193 · per review: $0.000539
Cost per order (6 chat replies + 1 review): $0.001696
