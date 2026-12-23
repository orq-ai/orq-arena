"""`orq-arena report` must rebuild the numbers the run itself printed.

The regression: a parallel run resampled rounds in the order matches finished,
while the log holds them in the order rounds finished. Same seed, different
resamples, so a rebuilt page showed other confidence intervals.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from orq_arena.arena.battle import MatchResult
from orq_arena.config import ArenaConfig
from orq_arena.data.prompts import PromptItem
from orq_arena.data.schemas import BattleRecord, load_records
from orq_arena.tournament import driver

CFG = ArenaConfig.model_validate(
    {
        "candidates": [{"model_id": m} for m in ("p/zed", "p/mid", "p/abe")],
        "judges": ["q/j1", "q/j2"],
    }
)


class InterleavedBattle:
    """Later matches play faster, so rounds from all of them mix in the log."""

    def __init__(self, **kw):
        self.a, self.b, self.keep = kw["candidate_a"], kw["candidate_b"], kw["on_record"]
        self.speed = int(kw["match_id"][1:])

    async def run(self) -> MatchResult:
        battles = []
        for n in range(8):
            for _ in range(5 - self.speed):
                await asyncio.sleep(0)
            verdict = "ABA"[(n + self.speed) % 3]
            rec = BattleRecord(
                prompt_hash=f"h{n}",
                prompt_text=f"p{n}",
                model_a=self.a.name,
                model_b=self.b.name,
                model_a_id=self.a.model_id,
                model_b_id=self.b.model_id,
                response_a="x" * (n + 1),
                response_b="y" * 5,
                majority_verdict=verdict,
            )
            battles.append(rec)
            self.keep(rec)
        return MatchResult(winner=self.a, loser=self.b, draw=False, battles=battles)


async def test_a_rebuilt_report_matches_the_live_one(tmp_path, monkeypatch):
    live: dict = {}

    async def _no_prices(_gw):
        return {}

    monkeypatch.setattr(driver, "Battle", InterleavedBattle)
    monkeypatch.setattr(driver, "OrqGateway", lambda cfg: SimpleNamespace(client=None))
    monkeypatch.setattr("orq_arena.report.write_report", lambda *a, **kw: live.update(kw))
    monkeypatch.setattr("orq_arena.providers.models_list.fetch_price_map", _no_prices)

    log = tmp_path / "battles.jsonl"
    await driver.run_tournament(
        cfg=CFG,
        prompts=[PromptItem(text="p")],
        battle_log_path=str(log),
        events=asyncio.Queue(),
        concurrency=3,
    )
    records = load_records(log)
    pairs = [r.model_a + r.model_b for r in records]
    assert pairs != sorted(pairs, key=pairs.index), "rounds must interleave for this to test"

    _elo, rebuilt = driver.rebuild_from_log(CFG, records)
    assert live["report"]["elo_ci"] == rebuilt["elo_ci"]
    assert live["report"] == {**rebuilt, "by_model_names": live["report"]["by_model_names"]}
