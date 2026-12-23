"""Pre-run checks: exact call counts, a spend projection, a thinking probe.

Counts are exact. The dollar figures are not a guarantee, and the code no
longer pretends otherwise: prices come from the router's own catalog and every
output cap is assumed fully hit, but prompt tokens are estimated from character
count, which under-counts CJK, code and dense punctuation. Two figures come
out, because one number cannot honestly answer both questions a user has:
``projected_usd`` is what a clean run costs, and ``worst_case_usd`` adds the
retry every stream may take and the replacement panel every judge may need.
The probe automates the audit that caught kimi-k2.6 burning its whole token
budget on vendor-default thinking: one tiny call per candidate, flag anything
that produces reasoning despite its config.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import combinations
from typing import Any

from .candidates import CandidateSpec
from .config import ArenaConfig
from .data.prompts import PromptItem
from .providers.models_list import ModelEntry
from .providers.orq_gateway import OrqGateway

_PROBE_PROMPT = "Reply with the single word: ok"


@dataclass(frozen=True)
class CallCounts:
    matches: int
    rounds_per_match: int
    model_streams: int
    judge_calls: int  # panel × seat orders; replacements add more on failure
    probe_calls: int


def call_counts(cfg: ArenaConfig, prompts: list[PromptItem]) -> CallCounts:
    matches = len(list(combinations(cfg.candidates, 2)))
    rounds = min(cfg.match.max_rounds, len(prompts))
    return CallCounts(
        matches=matches,
        rounds_per_match=rounds,
        model_streams=matches * rounds * 2,
        judge_calls=matches * rounds * len(cfg.judges) * seat_orders(cfg),
        probe_calls=len(cfg.candidates) if cfg.preflight.thinking_probe else 0,
    )


def seat_orders(cfg: ArenaConfig) -> int:
    """Calls per judge per round: both seat orders, or one with ``judge_swap`` off."""
    return 2 if cfg.judge_swap else 1


_PROBE_MAX_TOKENS = 1000  # headroom for coerced minimum thinking budgets
# Judge input = prompt + both responses + instruction/criteria wrapper.
_JUDGE_WRAPPER_TOKENS = 300


def _est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass(frozen=True)
class CostRow:
    """One line of the run-plan cost table; usd=None means unpriced, not $0."""

    role: str  # "candidate" | "judge" | "replacement" | "probe"
    model_id: str
    calls: int  # streams for candidates, judge calls for judges, probes for probe
    price_in: float | None  # $/M input tokens; None when absent from the catalog
    price_out: float | None
    usd: float | None


@dataclass(frozen=True)
class CostProjection:
    """What a run costs, with every output cap assumed fully hit.

    Two figures, because a single one would have to lie about something.
    ``projected_usd`` prices the calls a clean run makes. ``worst_case_usd``
    adds the failure paths that spend real money without appearing in any call
    count: the one retry each stream takes, and a replacement panel for every
    judge call, when replacements are configured. Neither is a hard bound,
    since prompt tokens are estimated from characters; see the module docstring.
    """

    projected_usd: float
    worst_case_usd: float
    models_usd: float
    judges_usd: float
    probe_usd: float
    unpriced: list[str]  # router ids absent from the catalog, excluded
    rows: tuple[CostRow, ...] = ()


def cost_projection(
    cfg: ArenaConfig,
    prompts: list[PromptItem],
    counts: CallCounts,
    prices: dict[str, tuple[float, float]],
) -> CostProjection:
    """Price the run from exact call counts, config caps and catalog prices.

    Estimated inputs: prompt tokens (chars/4, taken at the longest prompt) and
    the judge-input term, which assumes both responses hit the model output
    cap. Retries and replacement judges never appear in a call count, so they
    are priced into ``worst_case_usd`` rather than left for the user to discover
    on the invoice.
    """
    prompt_tok = max((_est_tokens(p.text) for p in prompts), default=1)
    rounds = counts.rounds_per_match
    n = len(cfg.candidates)
    unpriced: list[str] = []
    rows: list[CostRow] = []

    models_usd = 0.0
    max_cap = 0
    for w in cfg.candidates:
        cap = w.max_tokens or cfg.gateway.candidate_max_tokens
        max_cap = max(max_cap, cap)
        streams = (n - 1) * rounds  # each candidate meets every other once
        if w.model_id not in prices:
            unpriced.append(w.model_id)
            rows.append(CostRow("candidate", w.model_id, streams, None, None, None))
            continue
        cin, cout = prices[w.model_id]
        usd = streams * (cin * prompt_tok + cout * cap) / 1e6
        models_usd += usd
        rows.append(CostRow("candidate", w.model_id, streams, cin, cout, usd))

    judge_in_tok = prompt_tok + 2 * max_cap + _JUDGE_WRAPPER_TOKENS
    # A decision judge returns a probability per option, not text: the Decisions
    # API bills input tokens only, whatever the model's chat output rate is.
    judge_out_tok = 0 if cfg.judge_api == "decisions" else cfg.gateway.judge_max_tokens
    judges_usd = 0.0
    calls_per_judge = counts.matches * rounds * seat_orders(cfg)
    for j in cfg.judges:
        if j not in prices:
            unpriced.append(j)
            rows.append(CostRow("judge", j, calls_per_judge, None, None, None))
            continue
        cin, cout = prices[j]
        usd = calls_per_judge * (cin * judge_in_tok + cout * judge_out_tok) / 1e6
        judges_usd += usd
        rows.append(CostRow("judge", j, calls_per_judge, cin, cout, usd))

    probe_usd = 0.0
    if counts.probe_calls:
        probe_prompt_tok = _est_tokens(_PROBE_PROMPT)
        for w in cfg.candidates:
            if w.model_id not in prices:
                continue  # already recorded above
            cin, cout = prices[w.model_id]
            probe_usd += (cin * probe_prompt_tok + cout * _PROBE_MAX_TOKENS) / 1e6
        rows.append(CostRow("probe", "thinking probe", counts.probe_calls, None, None, probe_usd))

    # Stand-ins are priced at their own worst rate, not the primary panel's: a
    # cheap panel backed by an expensive replacement would otherwise slip past
    # the figure entirely.
    replacement_usd = 0.0
    if cfg.replacement_judges:
        per_call = [
            (prices[j][0] * judge_in_tok + prices[j][1] * judge_out_tok) / 1e6
            for j in cfg.replacement_judges
            if j in prices
        ]
        unpriced.extend(j for j in cfg.replacement_judges if j not in prices)
        # Every primary call failing and being stood in for is the bound.
        replacement_usd = max(per_call, default=0.0) * calls_per_judge * len(cfg.judges)
        rows.append(
            CostRow(
                "replacement",
                ", ".join(cfg.replacement_judges),
                0,  # only on failure; no call is scheduled up front
                None,
                None,
                replacement_usd or None,
            )
        )

    projected = models_usd + judges_usd + probe_usd
    # Failure paths that spend money without adding a call to any count:
    # `_generate_side` retries a dead stream once, and evaluatorq promotes a
    # stand-in for a judge call that errors outright.
    worst_case = projected + models_usd + replacement_usd
    return CostProjection(
        projected_usd=projected,
        worst_case_usd=worst_case,
        models_usd=models_usd,
        judges_usd=judges_usd,
        probe_usd=probe_usd,
        unpriced=sorted(set(unpriced)),
        rows=tuple(rows),
    )


def referenced_models(cfg: ArenaConfig) -> list[str]:
    """Every model id the config names: candidates, judges, stand-in judges."""
    return [
        *(w.model_id for w in cfg.candidates),
        *cfg.judges,
        *cfg.replacement_judges,
    ]


def _deprecation_date(entry: ModelEntry) -> str:
    """`` (deprecation date YYYY-MM-DD)`` for a warning line, or ``""``.

    The catalog sends Unix seconds. A value in another unit (milliseconds, say)
    is out of range for a date and raises, and an advisory line is not worth
    stopping a run before its plan prints. The date is dropped instead; the
    model is still reported as deprecated.
    """
    if not entry.deprecation:
        return ""
    try:
        day = datetime.fromtimestamp(entry.deprecation, timezone.utc).date()
    except (ValueError, OverflowError, OSError):
        return ""
    return f" (deprecation date {day})"


def config_warnings(
    cfg: ArenaConfig,
    catalog: dict[str, ModelEntry],
    unchecked: Collection[str] = frozenset(),
) -> list[str]:
    """What the catalog knows that the config should hear about, or ``[]``.

    Advisory only. Every one of these describes a run that still starts, so none
    of them blocks, and the shipped configs already name models the catalog does
    not list.

    "Not listed" and "deprecated" are separate facts, and the catalog's list
    cannot tell them apart: it never includes a deprecated model, so both are
    simply absent from it. The caller therefore passes a catalog from
    `fetch_catalog_covering`, which asks for each unlisted model by id. A
    deprecated model comes back flagged, with its date, and takes the deprecated
    branch here; one the catalog has no entry for at all stays unlisted.

    ``unchecked`` names the models whose lookup got no answer (a 503, a 429, a
    timeout). Nothing is known about those, so they are reported as not checked.
    Saying "no entry, check the id" about them would blame a correct id for the
    catalog's bad minute.

    An empty catalog means it could not be read, not that every model is
    unknown, so no per-model warning is made up from it. It is still reported, as
    one line saying the check did not run. Returning nothing made an outage look
    exactly like a clean config.
    """
    if not catalog:
        return [
            "the model catalog could not be read, so this config was not checked "
            "against it. Unlisted or deprecated models and judges without a responses "
            "endpoint would not be reported for this run."
        ]

    judges = [*cfg.judges, *cfg.replacement_judges]

    unknown: list[str] = []
    not_checked: list[str] = []
    deprecated: list[str] = []
    for model_id in dict.fromkeys(referenced_models(cfg)):
        entry = catalog.get(model_id)
        if entry is None:
            (not_checked if model_id in unchecked else unknown).append(model_id)
        elif entry.deprecated:
            deprecated.append(f"{model_id}{_deprecation_date(entry)}")

    # Only prompted judges take evaluatorq's Responses path; a candidate is
    # streamed over chat completions regardless of what else it supports, and a
    # decision judge answers on the Decisions API.
    no_responses = sorted(
        {
            j
            for j in judges
            if cfg.judge_api == "llm"
            and (e := catalog.get(j)) is not None
            and not e.has_responses
            and e.is_chat
        }
    )

    warnings: list[str] = []
    if unknown:
        warnings.append(
            f"not in the model catalog: {', '.join(sorted(unknown))}. "
            "The catalog has no entry for them, so check the id. The run still calls "
            "them; the cost projection cannot price them."
        )
    if not_checked:
        warnings.append(
            f"could not be checked against the model catalog: {', '.join(sorted(not_checked))}. "
            "They are not in its list, and the lookup that would say whether they are "
            "deprecated or unknown did not answer. This says nothing about the ids."
        )
    if deprecated:
        warnings.append(
            f"the catalog marks these as deprecated: {', '.join(sorted(deprecated))}. "
            "Pick a successor before they stop routing."
        )
    if no_responses:
        warnings.append(
            f"judges without a responses endpoint: {', '.join(no_responses)}. "
            "evaluatorq judges over the router's Responses endpoint because that is the "
            "one the router prices; these fall back to chat completions and their judge "
            "cost goes unattributed."
        )
    return warnings


def answers_on(judge_api: str, entry: ModelEntry | None) -> bool:
    """Whether a judge can answer on ``judge_api``. A model the catalog does not
    list gets the benefit of the doubt; `config_warnings` already flags it."""
    if entry is None:
        return True
    if judge_api == "decisions":
        return entry.has_decisions
    return entry.is_chat or not entry.has_decisions


def judge_api_errors(cfg: ArenaConfig, catalog: dict[str, ModelEntry]) -> list[str]:
    """Judges that cannot answer on the endpoint ``judge_api`` names. Blocking.

    Every call such a judge makes would fail, so the run would pay for every
    candidate response and then decide nothing.
    """
    wrong = [
        j
        for j in dict.fromkeys([*cfg.judges, *cfg.replacement_judges])
        if not answers_on(cfg.judge_api, catalog.get(j))
    ]
    if not wrong:
        return []
    if cfg.judge_api == "decisions":
        return [
            f"judge_api is decisions, but these judges do not serve the Decisions API: "
            f"{', '.join(wrong)}. Pick decision models (typesafe/jev-latest, "
            "orq/decider-4b, openai/gpt-6-luna), or set judge_api: llm."
        ]
    return [
        f"these judges answer only on the Decisions API: {', '.join(wrong)}. "
        "Set judge_api: decisions to seat them, or pick chat models for an llm panel."
    ]


def judge_quorum_errors(cfg: ArenaConfig) -> list[str]:
    """Matches whose panel cannot reach ``min_successful_judges``. Blocking.

    A judge never scores its own match (``Battle.__init__``), so one that is also
    a candidate leaves a smaller panel in every match it plays. evaluatorq refuses
    a quorum above the panel size, and the refusal used to land when that match
    started, after the matches before it were already paid for.
    """
    quorum = cfg.min_successful_judges
    judges = list(dict.fromkeys(cfg.judges))
    if len(judges) < quorum:
        return [
            f"min_successful_judges is {quorum}, but the config has {len(judges)} distinct "
            "judge(s), so no round could reach a verdict. Add judges, or lower "
            "min_successful_judges."
        ]
    short = [
        (f"{a.name} vs {b.name} ({n} left)", n)
        for a, b in combinations(cfg.candidates, 2)
        if (n := sum(j not in (a.model_id, b.model_id) for j in judges)) < quorum
    ]
    if not short:
        return []
    playing = [j for j in judges if j in {c.model_id for c in cfg.candidates}]
    more = f" and {len(short) - 3} more" if len(short) > 3 else ""
    # A quorum of 1 is the minimum, so lowering it cannot save a match with no judge.
    lower = ", or lower min_successful_judges" if min(n for _, n in short) else ""
    return [
        f"a judge never scores its own match, and these models judge and compete: {', '.join(playing)}. "
        f"That leaves too few judges for min_successful_judges: {quorum} in "
        f"{', '.join(match for match, _ in short[:3])}{more}. "
        f"Add judges from outside the pool{lower}."
    ]


def judge_context_warnings(
    cfg: ArenaConfig, prompts: list[PromptItem], catalog: dict[str, ModelEntry]
) -> list[str]:
    """Judges whose context window a round may overflow: prompt plus two capped responses.

    Matters most for decision models, whose windows are small (orq/decider-4b
    has 32k). Advisory: real responses rarely hit the cap.
    """
    prompt_tok = max((_est_tokens(p.text) for p in prompts), default=1)
    max_cap = max(
        (w.max_tokens or cfg.gateway.candidate_max_tokens for w in cfg.candidates), default=0
    )
    need = prompt_tok + 2 * max_cap + _JUDGE_WRAPPER_TOKENS
    tight = [
        f"{j} ({e.context_window:,})"
        for j in dict.fromkeys([*cfg.judges, *cfg.replacement_judges])
        if (e := catalog.get(j)) is not None and e.context_window and e.context_window < need
    ]
    if not tight:
        return []
    return [
        f"a round can reach ~{need:,} judge input tokens (longest prompt plus two responses "
        f"at their cap), over these judges' context windows: {', '.join(tight)}. "
        "A round that overflows fails for that judge; lower candidate max_tokens to be safe."
    ]


async def _probe_one(gateway: OrqGateway, w: CandidateSpec) -> tuple[str, dict[str, Any]]:
    usage: dict[str, Any] = {}
    think_chunks = 0
    try:
        async for kind, _piece in gateway.stream_completion(
            model=w.model_id,
            prompt=_PROBE_PROMPT,
            max_tokens=_PROBE_MAX_TOKENS,
            extra_body=w.reasoning,
            usage_out=usage,
        ):
            if kind == "think":
                think_chunks += 1
        reasoning_tokens = usage.get("reasoning_tokens", 0)
        # The router under-reports reasoning_tokens on some providers
        # (Anthropic returns 0 while thinking), visible CoT chunks count too.
        thinks = reasoning_tokens > 0 or think_chunks > 0
        return w.name, {
            "model": w.model_id,
            "reasoning_tokens": reasoning_tokens,
            "cot_chunks": think_chunks,
            "thinks": thinks,
            "configured": w.thinking_enabled,
            "error": None,
        }
    except Exception as exc:
        return w.name, {
            "model": w.model_id,
            "reasoning_tokens": 0,
            "cot_chunks": 0,
            "thinks": False,
            "configured": w.thinking_enabled,
            "error": str(exc)[:200],
        }


async def thinking_probe(cfg: ArenaConfig) -> dict[str, dict[str, Any]]:
    """One tiny call per candidate; returns {name: probe result}."""
    gateway = OrqGateway(cfg.gateway)
    results = await asyncio.gather(*(_probe_one(gateway, w) for w in cfg.candidates))
    return dict(results)


def surprises(probe: dict[str, dict[str, Any]]) -> list[str]:
    """Candidates whose observed thinking contradicts their config."""
    return [
        name
        for name, r in probe.items()
        if r["error"] is None and r["thinks"] and not r["configured"]
    ]


def judge_family_overlaps(judges: list[str], candidates: list[CandidateSpec]) -> list[str]:
    """Judges sharing a provider family with a contestant.

    Self-preference bias rides on stylistic self-recognition (Panickssery et
    al., NeurIPS 2024): a judge favors its own family's prose, and neither
    blinding nor seat-swapping corrects it. Exact self-judging is already
    excluded per match; this flags the family-level residue so the ranking
    ships with a warning instead of a hidden thumb on the scale.
    """

    # ponytail: provider prefix as family proxy; per-provider lineage tables
    # if one provider ever hosts unrelated model families
    def fam(model_id: str) -> str:
        return model_id.split("/", 1)[0].lower()

    candidate_fams = {fam(c.model_id) for c in candidates}
    return [j for j in judges if fam(j) in candidate_fams]
