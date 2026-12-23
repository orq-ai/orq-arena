# Example configs

Ready-to-run model pools. Point `--config` at any of them; bring your own prompts
with `--prompts`. The pools were last refreshed on 2026-12-23, when every id was
checked to answer in the reference workspace. Models retire quickly, so run
`orq-arena refresh-catalog --show` if one stops answering.

| Config | Models | Providers | Thinking | For |
|--------|--------|-----------|----------|-----|
| [`../orq_arena.yaml`](../orq_arena.yaml) | 8 | 5 | uniform OFF | The default: a fair apples-to-apples ELO |
| [`reasoning_arena.yaml`](reasoning_arena.yaml) | 8 | 6 | uniform ON | Does thinking help on your prompts? |
| [`frontier_8.yaml`](frontier_8.yaml) | 8 | 6 | vendor default | Strong current models, each at its best |
| [`budget_8.yaml`](budget_8.yaml) | 8 | 8 | vendor default | Which cheap/fast model wins on your prompts |
| [`frontier_16.yaml`](frontier_16.yaml) | 16 | 10 | vendor default | Big-field stress test + preference-data generation |

Pool size drives cost: an N-model pool runs C(N,2) matches (28 for 8, 120 for
16), each `match.max_rounds` rounds. Every run prints a spend projection and
asks once before spending anything.

Notes:
- **Thinking on/off.** The default and `reasoning_arena` pin a uniform reasoning
  effort for a fair comparison. `frontier_*` and `budget_8` set no `reasoning:`
  key at all, so every model runs at its vendor default (best) effort and
  compares at full strength rather than under a cap; the preflight thinking
  probe reports what each one actually did.
- **The default pool is not the newest models.** It keeps only models that spent no
  reasoning tokens when told not to think, and the newest Claude models think
  anyway. For the newest models use `frontier_*`.
- **Pools that think get more output room.** Models that reason before they answer
  can run out mid-thought at the default 2048 cap and return a cut-off or empty
  answer, so `frontier_*` and `budget_8` set `gateway.candidate_max_tokens` to 4096
  and give the longest thinkers a `max_tokens` of 8000; `reasoning_arena` raises
  `gateway.candidate_max_tokens` to 16000 instead. A cap is a ceiling, not a target.
- **Judge/candidate family overlap.** Every config seats the same decision-model
  panel (jev-latest, pplx-decider-v1-27b, gpt-6-luna, with decider-4b as the
  stand-in), see [the research note](../docs/research/llm-judges-vs-decision-models.md).
  Only gpt-6-luna shares a family (OpenAI) with the pools; the preflight and the
  report flag it. Swap in out-of-family judges when you intend to defend the numbers.
