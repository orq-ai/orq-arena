# Configuration Reference

Complete reference for every configuration surface in orq-arena: the environment variables
it reads, the YAML config files under the project root and `configs/`, and the prompts
file format. The tool is configured by two layers:

1. A `.env` file holding the single secret orq-arena needs (`ORQ_API_KEY`), loaded at CLI
   startup.
2. A YAML file (`orq_arena.yaml` by default) describing match rules, the gateway client, the
   candidate pool, and the judge panel, parsed and validated into an `ArenaConfig` Pydantic
   model.

The source of truth for every key below is `src/orq_arena/config.py` (models `MatchRules`,
`OrqAIGatewayConfig`, `PreflightConfig`, `ArenaConfig`) and `src/orq_arena/candidates.py`
(`CandidateSpec`). All file paths in this document are relative to the project root.

---

## Environment Variables

Copy the template and fill it in before running anything that calls a real model:

```bash
cp .env.example .env
```

| Variable | Required | Default | Description |
|---|---|---|---|
| `ORQ_API_KEY` | Required for live runs | (none) | The only secret orq-arena needs. Every candidate, judge, and preflight-probe call goes through the orq.ai router gateway with this one key; the run fails up front with `ORQ_API_KEY is not set.` followed by `orq api-keys create --name orq-arena`, preceded by `orq auth login` when the CLI is not already logged in. A key that is set but rejected by the router is caught by the preflight credential probe, before the run spends anything. Create one in your workspace settings, as [`.env.example`](https://github.com/orq-ai/orq-arena/blob/master/.env.example) points to, or per the [API keys guide](https://docs.orq.ai/docs/ai-studio/organization/api-keys). |
| `ORQ_BASE_URL` | No | `https://my.orq.ai` | Points completions, the credential probe **and** the model/price catalog at a different orq.ai host (staging, a proxy). Honoured only while `gateway.base_url` names the orq router (the default, or its older spelling `https://api.orq.ai/v3/router`): setting any other URL in the YAML is a bring-your-own-endpoint opt-out that wins outright, so the run can never be split between two hosts. Export it yourself when you need it, or set it in `.env` next to the key it belongs to (see [`.env` loading](#env-loading)). |
| `ORQ_ARENA_THEME` | No | `orq-arena` | Colour theme of the live TUI (`--tui`). The other built-in theme is `crt-neon`; it is also reachable from the TUI's command palette. |
| `CI` | No | (unset) | When set to any non-empty value, `run --open` and `annotate` never open a browser tab (`annotate --serve` still opens its local URL). They already skip it when stdout is not a terminal. |

Notes:

- `ORQ_API_KEY` is **not** required for `orq-arena pool` (prints the candidate pool, never
  constructs a gateway), the log-reading commands (`report`, `annotate`, `anchor`), or
  `refresh-catalog`. The model catalog is a public endpoint, so prices and the model list
  are available with no key at all; a key only narrows the list to what your workspace has
  enabled.

### `.env` loading

Every CLI invocation reads `./.env` once before any subcommand runs. It parses `KEY=VALUE`
lines (skipping blanks and `#` comments, stripping surrounding quotes). **The real shell
environment always wins**; `.env` only fills in what the shell hasn't set. A missing `.env` is
silently fine.

Only three variables are read from the file; anything else in it is ignored:

- `ORQ_API_KEY` and `ORQ_ARENA_THEME`.
- `ORQ_BASE_URL`, but only when the `ORQ_API_KEY` in use comes from the same file. Otherwise it
  is ignored with a warning. This stops a `.env` in a folder you did not write from sending the
  key in your shell to another host. To combine a key from your shell with another host, export
  both.

`.env` is git-ignored; `.env.example` is the committed template with `ORQ_API_KEY=` blank.

---

## Config Files

| File | Purpose |
|---|---|
| `orq_arena.yaml` | The default model pool + rules, shipped at the project root. It is the `--config` default (`DEFAULT_CONFIG = "orq_arena.yaml"` in `src/orq_arena/cli.py`) only for `rejudge`, `report` and `refresh-catalog`; `run` and `pool` need `--config` spelled out. Ships 8 candidates, uniform thinking-**OFF**, so the ELO compares models rather than vendor default reasoning settings. |
| `configs/reasoning_arena.yaml` | Uniform thinking-**ON** counterpart of the default file, the "does thinking help?" benchmark. Not loaded automatically; run it explicitly with `--config configs/reasoning_arena.yaml`. |
| `configs/frontier_8.yaml`, `configs/budget_8.yaml`, `configs/frontier_16.yaml` | Ready-made pools at vendor default effort: strong current models, small and fast ones, and a 16-model stress test. See [`configs/README.md`](https://github.com/orq-ai/orq-arena/blob/master/configs/README.md). |
| `examples/quickstart/config.yaml` | The pool and LLM panel behind the committed quickstart log. See [`examples/quickstart/README.md`](https://github.com/orq-ai/orq-arena/blob/master/examples/quickstart/README.md). |
| `docs/research/configs/*.yaml` | The configs the [LLM judges vs decision models](research/llm-judges-vs-decision-models.md) study ran, kept so its commands can be repeated. |

Any YAML path can be passed to `--config`; `load_config()` (`src/orq_arena/config.py`) reads it
with `yaml.safe_load` and validates it into an `ArenaConfig` via
`ArenaConfig.model_validate(raw)`. There is no `${VAR}` environment-variable substitution inside
the YAML, every value is literal. Unknown keys are rejected, not ignored: a typo such as
`replacment_judges:` fails the load with a did-you-mean suggestion instead of silently
configuring nothing.

### Which commands take `--config`

| Command | `--config` behavior |
|---|---|
| `orq-arena run` | Required, no default. The YAML candidates are used as-is; the run is headless by default (`--tui` opts into the live show). |
| `orq-arena pool` | Required, no default. Prints the configured candidate pool. |
| `orq-arena rejudge` | Defaults to `orq_arena.yaml`. Supplies `gateway`, `criteria` (unless `--criteria` overrides it), `judge_api` (unless `--judge-api` overrides it), `judge_swap`, `min_successful_judges`, `judge_abstain_below` (kept only when the new panel answers on `decisions`), and `replacement_judges` (only the stand-ins that answer on the new panel's endpoint; the command names any it drops). Its `candidates` supply the display names in the printed rankings, and resolve the contestants for self-judge exclusion only when the log has no run manifest beside it. The panel itself always comes from `--judge`. |
| `orq-arena report` | Reads run identity from the log's `*.run.json` manifest. `orq_arena.yaml` is only a fallback for a log with no manifest; passing `--config` explicitly overrides the manifest and is disclosed on the page. |
| `orq-arena refresh-catalog` | Defaults to `orq_arena.yaml`. Only `gateway` is used, to re-fetch the model catalog (public; a key narrows it to what the workspace has enabled). The rest of the file is still validated. |

---

## `orq_arena.yaml` field reference

A minimal example, drawn from the real shipped file (some `candidates` entries and all-default
sections omitted for brevity, the code default is noted inline where a key isn't set in the
shipped file):

```yaml
match:
  max_rounds: 5
  # starting_hp / damage_unanimous / damage_majority are TUI-presentation-only
  # knobs (the rating never sees them); they take code defaults if omitted.
  starting_hp: 100
  damage_unanimous: 30
  damage_majority: 15

gateway:
  base_url: https://my.orq.ai/v3/router
  candidate_max_tokens: 2048
  judge_max_tokens: 2048
  stream_read_timeout_s: 1200
  judge_timeout_ms: 90000

# preflight and headless_concurrency not set in the shipped
# file - both take their code defaults (see tables below).

candidates:
  - model_id: anthropic/claude-opus-4-8
  - model_id: openai/gpt-6.1-terra
    reasoning: { reasoning_effort: none }
  - model_id: google/gemini-3.1-pro-preview
    reasoning: { thinking: { type: disabled } }
  # ...5 more candidates in the shipped orq_arena.yaml

judge_api: decisions
judges:
  - typesafe/jev-latest
  - perplexity/pplx-decider-v1-27b
  - openai/gpt-6-luna

replacement_judges:
  - orq/decider-4b

criteria: >-
  Accuracy and correctness, helpfulness and completeness, clarity, and
  relevance to the prompt.

min_successful_judges: 2
```

### `match` (`MatchRules`)

Only `max_rounds` affects what gets rated. `starting_hp`, `damage_unanimous`, and
`damage_majority` are **TUI-presentation-only** knobs. Hit points are the fighting-game
style health bar each model carries in the live show; the engine no longer tracks them, so
these keys feed nothing but that display. The TUI recomputes hit points, damage tiers, and
knockouts client-side from the judged verdicts; the rating never sees any of them.

| Key | Type | Default | Effect |
|---|---|---|---|
| `max_rounds` | `int` | `5` | Prompt cap per match. The actual number of rounds run is `min(max_rounds, len(prompts))` (`preflight.call_counts`), a smaller prompts file also shortens matches. **The only match key that affects the rating.** |
| `starting_hp` | `int` | `100` | **TUI-only.** Hit points each candidate's health bar starts a match with, in the live show. Never read by the rating. |
| `damage_unanimous` | `int` | `30` | **TUI-only.** Hit points the show's bar subtracts when a round's decisive votes agree unanimously. Presentation drama only; the rating is decided by judged round wins, not hit points. |
| `damage_majority` | `int` | `15` | **TUI-only.** Hit points the show's bar subtracts on a decisive but non-unanimous (split) verdict. Presentation drama only. |

Verdict pacing is no longer a config key: the seconds the TUI holds on each verdict before the
next round is a code constant, `VERDICT_HOLD_S` in `src/orq_arena/tui/hp.py` (headless runs never
pause). The match winner is the side with more judged round wins (equal round wins is a draw, an
empty winner), and every prompt in the drawn slice is always judged regardless of where the
on-screen health bar happens to sit.

### `gateway` (`OrqAIGatewayConfig`)

| Key | Type | Default | Effect |
|---|---|---|---|
| `base_url` | `str` | `"https://my.orq.ai/v3/router"` | Base URL for the `AsyncOpenAI` client (`OrqGateway.__init__`, `src/orq_arena/providers/orq_gateway.py`). One OpenAI-compatible endpoint fronts every provider, models, judges, and the preflight probe all share it. Left at the default, host resolution is delegated to evaluatorq and honours `ORQ_BASE_URL`. `https://api.orq.ai/v3/router`, the default before `my.orq.ai`, is the same service and is treated the same way, so a config written then keeps working unchanged. Any other URL here opts out of that entirely (see [Alternate configs and overrides](#alternate-configs-and-overrides)). |
| `candidate_max_tokens` | `int` | `2048` | Default per-response output cap for candidate completions (`stream_completion`'s `max_tokens=max_tokens or self._cfg.candidate_max_tokens`). Too low truncates long or creative answers, a cut response is flagged `✂ truncated` in the TUI response panel (`src/orq_arena/tui/widgets/response_panel.py`) and judges tend to penalize it. Overridden per-candidate by `candidates[].max_tokens`. |
| `judge_max_tokens` | `int` | `2048` | Output cap for prompted judge calls, passed to evaluatorq's `llm_jury_pairwise(max_tokens=...)` (`make_jury`, `src/orq_arena/judging.py`). Read only with `judge_api: llm`; a decision judge returns probabilities, not text, and never sees it. A **cap, not a target**: it costs nothing extra on frugal judges. Thinking-by-default judges (e.g. `gemini-2.5-flash`) burn reasoning tokens before writing a verdict; a low cap starves the verdict entirely and fails the vote (the codebase's own regression case: `512` produced a `LengthFinishReasonError` on every one of that judge's votes). `2048` leaves headroom without materially raising cost on a cheap LLM panel. |
| `stream_read_timeout_s` | `int` | `1200` | Max **silence** between stream chunks, in seconds, before the client treats the connection as dead (`httpx.Timeout(read=float(stream_read_timeout_s), ...)` in `OrqGateway.__init__`). This is a read-gap timeout, not a total-duration cap, a thinking model that pauses for minutes before its first token is fine as long as chunks keep arriving within this gap. A stream that goes silent longer than this is retried once, then the round is voided (logged, shown, excluded from scoring). `1200s` = 20 minutes, deliberately generous. |
| `judge_timeout_ms` | `int` | `90000` | Per-judge-call timeout in milliseconds, passed to evaluatorq's `llm_jury_pairwise(timeout_ms=...)` (`make_jury`, `src/orq_arena/judging.py`). `90000` (90s) is also evaluatorq's own library default for this parameter. |

Not configurable via YAML: `connect=10.0`, `write=60.0`, and `pool=60.0` second timeouts are
hardcoded in `OrqGateway.__init__` alongside `stream_read_timeout_s`, only the read-gap timeout
is exposed as a config key. The preflight probe call (see below) also uses a hardcoded
`max_tokens=1000`, independent of `candidate_max_tokens`/`judge_max_tokens`.

### `preflight` (`PreflightConfig`)

| Key | Type | Default | Effect |
|---|---|---|---|
| `thinking_probe` | `bool` | `True` | Before a live run, sends one tiny probe call (`"Reply with the single word: ok"`) per candidate to detect vendor-default thinking that contradicts its `reasoning` config (`thinking_probe`, `src/orq_arena/preflight.py`). Surfaces as `🧠 … thinks despite config` in the CLI preflight output and footnotes the leaderboard for that candidate. Adds one extra call per candidate (`probe_calls` in `preflight.CallCounts`). Set `false` to skip those extra calls. |

### Top-level run settings (`ArenaConfig`)

| Key | Type | Default | Effect |
|---|---|---|---|
| `headless_concurrency` | `int` | `4` | Matches run in parallel under an `asyncio.Semaphore(max(1, headless_concurrency))` on headless runs, the default (`run_headless` → `run_tournament(concurrency=...)`, `src/orq_arena/headless.py`). The TUI (`--tui`) always passes `concurrency=1` internally so the live show stays one fight at a time. |

### `candidates` (the model pool)

`candidates: list[CandidateSpec]`: required at the top level, and the parsed list must contain at
least 2 entries (`ArenaConfig._validate`: `"Need at least 2 candidates, got {n}"`).

| Key | Type | Default | Effect |
|---|---|---|---|
| `model_id` | `str` | (required) | orq.ai router gateway model slug, e.g. `anthropic/claude-opus-4-8`. The only required field per candidate entry. |
| `name` | `str` | `""` → falls back to `short_model` | Display name used on the leaderboard, TUI cards, and arena events (`MatchStarted`/`MatchResolved`). Defaults to `model_id` with the provider prefix stripped (`"anthropic/claude-opus-4-8"` → `"claude-opus-4-8"`) and is **generated only to break a collision: when two candidates would answer to the same name, both fall back to their full model ids and the preflight says so**. A custom name is honoured as written unless it collides too; it then falls back the same way. Two cases still fail the load: the same `model_id` listed twice under one name (`Duplicate candidate ...: the same model_id is listed twice`), and a name that still clashes after the fallback, such as a custom name equal to another candidate's full id (`Duplicate candidate name ...; names must be unique`). Note: `battles.jsonl` records store both `short_model` (`model_a`/`model_b`) and the full router id (`model_a_id`/`model_b_id`); the id is what every per-model view keys on, because short names collide across providers. `name` is presentation-only. |
| `emblem` | `str` | `""` | Optional glyph/emoji shown before the orc name on the TUI candidate card (`src/orq_arena/tui/widgets/model_card.py`). Purely cosmetic. |
| `reasoning` | `dict \| null` | `None` | Raw router reasoning-control object, forwarded verbatim as `extra_body` on the completion request (`stream_completion`, `src/orq_arena/providers/orq_gateway.py`). Not interpreted beyond the `budget_tokens` cross-check below, the router normalizes it per provider. |
| `max_tokens` | `int \| null` | `None` → falls back to `gateway.candidate_max_tokens` | Per-candidate override of the response output cap. |

**Reasoning passthrough recipes** (forwarded untouched; the router normalizes per provider,
comment block in `orq_arena.yaml`):

```yaml
# OpenAI   -> reasoning: { reasoning_effort: low|medium|high }   (none on some models)
# Claude   -> reasoning: { thinking: { type: enabled, budget_tokens: 4096 } }
# Gemini 3 -> reasoning: { thinking: { type: enabled, thinking_level: low|high } }
```

To explicitly disable a think-by-default model (e.g. some Gemini models) for a uniform
thinking-OFF pool:

```yaml
reasoning: { thinking: { type: disabled } }
```

Some models accept this and think anyway (the Claude 5.5 models, for example). The preflight
thinking probe catches most of them, but it asks an easy question, so a model that decides per
prompt whether to think can pass it. After a run, `tokens_a_reasoning` and `tokens_b_reasoning` in
`battles.jsonl` show what each answer spent.

Cross-field validation: if `reasoning.thinking.budget_tokens` is set, it must be strictly less
than the candidate's effective cap (`max_tokens` if set, else `gateway.candidate_max_tokens`), a
config where the thinking budget meets or exceeds the output cap fails to load with
`ValueError: {name}: thinking budget_tokens ({budget}) must be < max_tokens ({cap})`
(`ArenaConfig._validate`, `src/orq_arena/config.py`).

The shipped `orq_arena.yaml` also documents which models it deliberately excludes from the
default pool because the router can't disable their thinking (see the comment below the `candidates` list
in that file), those belong in `configs/reasoning_arena.yaml` instead.

### `judges`, `replacement_judges`, `criteria`, `min_successful_judges`, `judge_api`, `judge_swap`, `judge_abstain_below`

| Key | Type | Default | Effect |
|---|---|---|---|
| `judges` | `list[str]` | (required, non-empty) | Router model ids forming the base judge panel handed to evaluatorq's `llm_jury_pairwise(judges=...)` (`make_jury`, `src/orq_arena/judging.py`). Must be non-empty, `ArenaConfig._validate` raises `ValueError("Judge panel is empty")` otherwise. Each judge votes on both seat orderings of every round, or on one when `judge_swap` is off. |
| `replacement_judges` | `list[str]` | `[]` | Neutral stand-ins promoted when a primary judge errors mid-run (`llm_jury_pairwise(replacement_judges=...)`). |
| `criteria` | `str` | `"Accuracy and correctness, helpfulness and completeness, clarity, and relevance to the prompt."` | Free-text criteria string every judge is given, what the jury is asked to judge on. Can be overridden for a single re-judge without editing the YAML via `orq-arena rejudge ... --criteria "..."`. |
| `min_successful_judges` | `int` | `2` | Minimum number of decisive reconciled votes required for a round to produce a real verdict. Fewer than this, and the round is `inconclusive`: dropped from the rating, and its prompt is used up, not replaced (a match draws `max_rounds` prompts and no more). A guard against a "jury of one" deciding a round. At least 1, and no more than the judges left once a match's own contestants are excluded; `run` checks this in preflight. |
| `judge_api` | `"llm"` or `"decisions"` | `"llm"` | Which router endpoint the judges answer on. `llm` prompts chat models for a JSON verdict with a written reason. `decisions` asks decision models one A/B/tie question through the orq.ai [Decisions API](https://docs.orq.ai/ai-gateway/features/decisions) and gets a probability per option back, billed on input tokens only. One mode per panel: the catalog marks some chat models (claude-haiku-4-5, gpt-oss) as decision-capable too, so the mode, not the model id, decides the endpoint. A judge that cannot answer on the chosen endpoint stops the run in preflight, before any spend; in decisions mode the preflight also checks that the key may call the Decisions API. See [the research note](research/llm-judges-vs-decision-models.md) for how the two compare. |
| `judge_swap` | `bool` | `true` | Show each judge both seat orders (A then B, B then A) and throw out a vote that flips. Off halves the judge calls, and the report then says position bias was not measured. |
| `judge_abstain_below` | `float` or `null` | `null` | Decisions mode only (the config refuses it otherwise), and strictly between 0 and 1. A vote whose winning option has a lower probability than this becomes an abstention, the same as a flipped vote. Off by default: a floor raises agreement on the rounds that stay decided but leaves fewer of them. |

**Self-judge exclusion:** per match, any judge whose `model_id` matches either contestant's
`model_id` is filtered out of that match's panel (`panel = [m for m in cfg.judges if m not in
contestants]`, `Battle.__init__`), and the same filter applies to `replacement_judges`. If that leaves any match with
fewer judges than `min_successful_judges`, `run` stops in preflight, before any spend, and names
the matches: add judges from outside the pool, or lower `min_successful_judges`.

**Family overlap warning:** the preflight also warns when a judge shares a provider prefix with
any candidate (`judge_family_overlaps`, `src/orq_arena/preflight.py`), and the run manifest
records it. Only the primary `judges` are checked; a stand-in from a candidate's family is not
flagged.

---

## Prompts file format

Prompts are not part of `ArenaConfig`, the file is a separate `--prompts` CLI flag on
`orq-arena run` (default `prompts/starter.jsonl`, `DEFAULT_PROMPTS` in `src/orq_arena/cli.py`). Format: one
JSON object per line (JSONL), parsed by `load_prompts()` into a list of `PromptItem`
(`src/orq_arena/data/prompts.py`).

Instead of a file path, `--prompts orq:<dataset_id>` pulls the datapoints of an
[orq.ai Dataset](https://docs.orq.ai/docs/ai-studio/optimize/datasets) through the orq-python
SDK, authenticated with the same `ORQ_API_KEY` as the gateway.
Mapping per datapoint: the last `user` message becomes the prompt text, `{{var}}` placeholders
are filled from the datapoint's `inputs`, multi-part content is joined, and datapoints without
a user message are skipped (the count is reported if the dataset yields nothing usable).
A datapoint's `inputs.category` becomes the prompt's category, falling back to `general` when
the datapoint doesn't set one; `expected_output` is not read today.
Each prompt carries its source `datapoint_id` in `prompt_metadata`, so every round in
`battles.jsonl` joins back to the exact datapoint that produced it.

When `--prompts orq:<dataset_id>` is used, the run also captures the dataset's identity:
`orq_dataset_meta()` (`src/orq_arena/data/prompts.py`) returns `{id, name, url}`, an orq.ai
studio link plus a display name fetched via the SDK's `datasets.retrieve` on a best-effort
basis (any failure, offline included, leaves the id standing in as the name, so a run is
never blocked on this call). This lands under a `dataset` key in `battles.run.json`, present
only for dataset-sourced runs, and `battles.report.html` links the dataset by that name.

| Field | Type | Required | Effect |
|---|---|---|---|
| `prompt` | `str` | Required (or `text`, see below) | The prompt text, becomes `PromptItem.text`. |
| `text` | `str` | Fallback for `prompt` | Read only if `prompt` is absent (`row.get("prompt") or row.get("text")`). A row with neither key is silently skipped. |
| `category` | `str` | Optional, default `"general"` | Feeds the per-category ELO slices on the leaderboard. Untagged rows land in `"general"`. |
| any other key | any | Optional | Carried verbatim as `prompt_metadata` on every battle record for that prompt in `battles.jsonl`, an opaque pass-through for joining rounds back to your source data (never sliced or judged on). |

`PromptItem` itself (`src/orq_arena/data/prompts.py`) is a frozen dataclass with three
fields: `text: str`, `category: str = "general"`, and `metadata: dict = {}`.

The shipped `prompts/starter.jsonl` has 30 prompts across four categories: `code` (8), `general`
(11), `math` (6), and `creative` (5). Example row:

```json
{"prompt": "Write a Python function that finds the longest palindromic substring in a given string. Explain your approach.", "category": "code", "length_bucket": "medium"}
```

Note: every row in the shipped file carries a `length_bucket` key (`short`/`medium`), it
is not read by `load_prompts()` today and has no effect on the run.

---

## Required vs Optional Settings

Settings that cause a hard failure (config load or first live call) if absent or invalid:

- `candidates`: required top-level key, must parse to at least 2 `CandidateSpec` entries, and each
  entry requires `model_id`. Missing/short lists fail `ArenaConfig` validation immediately.
- `judges`: required top-level key, must be a non-empty list.
- Any `candidates[].reasoning.thinking.budget_tokens` must be strictly less than that candidate's
  effective `max_tokens` (own override or `gateway.candidate_max_tokens`), or config loading fails.
- `ORQ_API_KEY` must be set in the real environment,
  not required to *load* the YAML, but the command stops with an error the moment any live
  call is attempted (`orq-arena run`, `rejudge`). Not needed for `orq-arena pool`, `report`,
  `annotate`, `anchor`, or `refresh-catalog`.
- Every match needs at least `min_successful_judges` judges that are not playing in it, or `run`
  stops in preflight.

Everything else is a Pydantic default and safe to omit from the YAML entirely:

| Key | Default |
|---|---|
| `match.max_rounds` | `5` |
| `match.starting_hp` (TUI-only) | `100` |
| `match.damage_unanimous` (TUI-only) | `30` |
| `match.damage_majority` (TUI-only) | `15` |
| `gateway.base_url` | `https://my.orq.ai/v3/router` |
| `gateway.candidate_max_tokens` | `2048` |
| `gateway.judge_max_tokens` | `2048` |
| `gateway.stream_read_timeout_s` | `1200` |
| `gateway.judge_timeout_ms` | `90000` |
| `preflight.thinking_probe` | `true` |
| `headless_concurrency` | `4` |
| `replacement_judges` | `[]` |
| `criteria` | `"Accuracy and correctness, helpfulness and completeness, clarity, and relevance to the prompt."` |
| `min_successful_judges` | `2` |
| `judge_api` | `"llm"` |
| `judge_swap` | `true` |
| `judge_abstain_below` | `null` |
| `candidates[].name` | short model id, or the full id when two candidates (custom names included) would share one |
| `candidates[].emblem` | `""` |
| `candidates[].reasoning` | `null` |
| `candidates[].max_tokens` | `null` (→ `gateway.candidate_max_tokens`) |

---

## Alternate configs and overrides

orq-arena is a CLI tool, not a deployed service, so it has no dev/staging/production split of
its own. The axes for changing behavior between runs are:

- **Different model pool / benchmark question:** pass a different YAML to `--config`. The two
  shipped presets are `orq_arena.yaml` (uniform thinking-OFF, the default) and
  `configs/reasoning_arena.yaml` (uniform thinking-ON), run the latter with
  `orq-arena run --config configs/reasoning_arena.yaml`. `load_config()` accepts any path.
  `orq-arena refresh-catalog --show` lists the catalog model ids to paste into the
  `candidates` list.
- **Different jury on an already-recorded run, no regeneration:** `orq-arena rejudge
  <log_path> --judge <id> [--judge <id> ...] [--criteria "..."]` re-scores the responses
  already in `battles.jsonl` with a new panel and/or criteria, without touching the YAML file.
- **Different gateway host:** two ways, and they do not mix.
    - `ORQ_BASE_URL` in the environment retargets an otherwise-default run: completions go
      through evaluatorq's shared resolver, and the catalog/price read follows the same host
      (`catalog_host`, `src/orq_arena/providers/models_list.py`). This is the staging path.
    - `gateway.base_url` in the YAML is the bring-your-own-endpoint opt-out. Setting it to
      anything other than the default makes the YAML win and `ORQ_BASE_URL` is ignored, for
      both completions and the catalog, so a run is never priced against one host while
      calling another.

### Regenerated / git-ignored files

These are run outputs, not configuration, do not hand-edit them as config, and note they are
git-ignored (`.gitignore`):

| File | Written by |
|---|---|
| `.env` | Hand-authored from `.env.example`; never committed. |
| `battles.jsonl` | `orq-arena run`, one row per judged round (`BattleRecord`, schema v5, written as each round resolves; includes per-model `ttft_a_ms`/`ttft_b_ms` and `duration_a_ms`/`duration_b_ms` timing fields, and the jury's per-round `judge_cost_usd` and `judge_ms`). |
| `battles.run.json` | `orq-arena run`, the run manifest (the config it ran, config + prompt hashes, the prompts path, the host the run actually used, panel, seed, agreement stats; also a `dataset` key with id, name, and studio URL for dataset-sourced runs). Holds no credential: `ORQ_API_KEY` is read from the environment and never enters the config. |
