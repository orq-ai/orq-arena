"""Battle record, schema v5, one JSONL row per judged (or voided) round.

v2 replaced the hand-rolled judge schema with evaluatorq's reconciled
``PairwiseVote`` dumps. v3 drops the arena HP bookkeeping (damage/hp fields):
HP was never scored, it's a TUI-only presentation the show now derives from
the judged verdicts. v4 adds `model_a_id`/`model_b_id`: short names collide across providers, so a
log carrying only the short name cannot always say which model answered. v5 adds
`judge_cost_usd` and `judge_ms`, what the panel cost and how long it took per
round. Old v2 to v4 logs still load (dropped fields are ignored, absent ids read
as empty, absent cost reads as unknown).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ..errors import UserError, parse_object, read_text


class BattleRecord(BaseModel):
    """A single prompt-turn battle record."""

    schema_version: int = 5

    prompt_hash: str
    prompt_text: str
    prompt_category: str = ""
    # Opaque pass-through from the prompt row (extra JSONL keys, or
    # datapoint_id on Dataset runs); joins rounds back to source data.
    prompt_metadata: dict[str, Any] = Field(default_factory=dict)

    model_a: str = Field(description="Normalized name of model A (short_model).")
    model_b: str = Field(description="Normalized name of model B.")
    # Full router ids. Short names can collide across providers
    # (openai/gpt-oss-120b vs groq/gpt-oss-120b), so a log that carries only
    # the short name cannot always say which model actually answered.
    # Empty on v3 logs written before this existed.
    model_a_id: str = ""
    model_b_id: str = ""
    response_a: str = ""
    response_b: str = ""

    # evaluatorq PairwiseVote dumps: model, vote, flipped, completed,
    # replacement, explanation, observations. A decision judge's observations
    # carry each seat order's probabilities (judging.vote_probabilities).
    judge_votes: list[dict[str, Any]] = Field(default_factory=list)
    majority_verdict: str = "inconclusive"  # 'A' | 'B' | 'tie' | 'inconclusive'
    winner: str = ""  # short_model | 'tie' | 'inconclusive' | 'void'

    tokens_a_in: int = 0
    tokens_a_out: int = 0
    tokens_a_reasoning: int = 0
    tokens_b_in: int = 0
    tokens_b_out: int = 0
    tokens_b_reasoning: int = 0
    finish_reason_a: str = ""
    finish_reason_b: str = ""
    ttft_a_ms: int = 0
    duration_a_ms: int = 0
    ttft_b_ms: int = 0
    duration_b_ms: int = 0
    judge_tokens_in: int = 0
    judge_tokens_out: int = 0
    # The panel's spend for this round as priced per call, None when any call went
    # unpriced or the log predates v5. Wall time of the jury call, both seat
    # orders and any stand-ins included.
    judge_cost_usd: float | None = None
    judge_ms: int = 0

    def rating_key(self, side: Literal["a", "b"]) -> str:
        """The key this record's model is known by on ``side``.

        The full router id when the record carries one, else the short name.
        Every per-model view keys on this: the rating, the length-controlled
        rating, verbosity, cost, speed and the annotation key. Short names
        collide across providers (openai/gpt-oss-120b vs groq/gpt-oss-120b), so
        a consumer that keys on the short name alone merges two models, and a
        consumer that disagrees with its neighbours shows them apart in one
        panel and merged in another.
        """
        return (
            (self.model_a_id or self.model_a) if side == "a" else (self.model_b_id or self.model_b)
        )

    # Set when the round was voided (stream failure after retry), such a
    # round is never judged and never scored.
    error: str | None = None

    timestamp: float = Field(default_factory=time.time)

    # --- arena bookkeeping ---
    tournament_id: str = ""
    match_id: str = ""
    round_number: int = 0


def load_records(log_path: str | Path) -> list[BattleRecord]:
    """Every record in a battle log, voided rounds included (unlike
    rejudge's judgeable-only loader). Missing file -> empty list."""
    if not Path(log_path).exists():
        return []
    records: list[BattleRecord] = []
    for n, line in enumerate(read_text(log_path).split("\n"), 1):
        if not line.strip():
            continue
        row = parse_object(line, f"{log_path}:{n}")
        try:
            records.append(BattleRecord.model_validate(row))
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(part) for part in first["loc"])
            raise UserError(
                f"{log_path}:{n}: not a battle record, {where}: {first['msg']}"
            ) from None
    return records
