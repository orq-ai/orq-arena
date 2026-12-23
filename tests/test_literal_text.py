"""Text from a model, a judge, a prompt or a provider error is shown as written.

It used to be spliced into Rich and Textual markup, where "[/INST]" is a closing
tag: headless runs lost their summary, and the TUI froze while the engine went
on spending.
"""

from __future__ import annotations

import io

import pytest
from rich.console import Console
from textual.app import App
from textual.widgets import Static

from orq_arena.data.schemas import BattleRecord
from orq_arena.events import RoundVoided, TournamentEnded
from orq_arena.headless import consume_events
from orq_arena.tui.screens.battle_browser import BattleBrowserScreen
from orq_arena.tui.screens.fight import FightScreen
from orq_arena.tui.screens.leaderboard import LeaderboardScreen
from orq_arena.tui.screens.title import RunPlanScreen
from tests.test_run_plan_screen import _plan

# The last ones get past textual's own escape(), or name a template variable.
HOSTILE = ["[/INST] hi", "[b]bold", "ends in \\", "[/", '[foo="', "x [foo", "$reason $name"]


@pytest.mark.parametrize("terminal", [True, False])
async def test_headless_prints_a_void_reason_as_written(terminal):
    import asyncio

    q: asyncio.Queue = asyncio.Queue()
    for text in HOSTILE:
        q.put_nowait(RoundVoided(match_id="M1", round_number=1, reason=text))
    q.put_nowait(TournamentEnded(champion="", elo={}, battle_log_path="x.jsonl"))
    out, err = io.StringIO(), io.StringIO()
    await consume_events(
        q,
        console=Console(file=out, width=120),
        err_console=Console(file=err, width=120, force_terminal=terminal, color_system=None),
        total_rounds=len(HOSTILE),
    )
    for text in HOSTILE:
        assert f"round void, {text}" in err.getvalue()
    assert "Final Results" in out.getvalue()


async def test_the_fight_screen_shows_text_as_written():
    screen = FightScreen(["j1"])
    app = App()
    async with app.run_test(size=(120, 40)) as pilot:
        await app.push_screen(screen)
        for text in HOSTILE:
            screen.set_prompt(1, text)
            screen.set_judge_verdict("j1", "A", text)
            screen.round_voided(text)
            await pilot.pause()
            assert text in str(screen._prompt.render())
            assert text in str(screen._judges["j1"].render())
            assert text in str(screen._status.render())


async def test_the_battle_browser_shows_text_as_written():
    def _rec(text, **kw):
        vote = {"model": "x/j", "vote": "A", "explanation": text}
        return BattleRecord(
            prompt_hash="h",
            prompt_text=text,
            model_a="ma",
            model_b="mb",
            response_a=text,
            response_b=text,
            judge_votes=[vote],
            **kw,
        )

    records = [
        _rec(t, majority_verdict="A", winner=t, prompt_category=t, match_id=t) for t in HOSTILE
    ]
    records += [_rec(t, winner="void", error=t) for t in HOSTILE]
    screen = BattleBrowserScreen(records)
    app = App()
    async with app.run_test(size=(120, 40)) as pilot:
        await app.push_screen(screen)
        for i, r in enumerate(records):
            await pilot.pause()
            assert r.prompt_text in str(screen._prompt.render())
            assert r.prompt_text in str(screen._judges.render())
            assert (r.error or r.winner) in str(screen._outcome.render())
            assert f"{r.match_id} · round" in str(screen._header.render())
            assert f"category {r.prompt_category or '-'}" in str(screen._header.render())
            if i < len(records) - 1:
                screen.action_next()


async def test_the_leaderboard_shows_a_failed_runs_error_as_written():
    """`_run_live` puts the exception text where the log path normally goes."""
    app = App()
    async with app.run_test(size=(120, 40)) as pilot:
        for text in HOSTILE:
            screen = LeaderboardScreen(elo={}, champion=text, log_path=text)
            await app.push_screen(screen)
            await pilot.pause()
            assert text in str(screen.query_one("#log-path").render())
            assert text in str(screen.query_one("#champion").render())


async def test_the_run_plan_shows_text_as_written():
    """Probe lines quote provider errors; categories come from the prompts file."""
    app = App()
    async with app.run_test(size=(120, 50)) as pilot:
        for text in HOSTILE:
            plan = _plan() | {
                "probe_lines": [text],
                "prompts_label": f"file {text}",
                "prompt_categories": {text: 1, "z": 2},
                "log_path": f"log {text}",
            }
            screen = RunPlanScreen(plan)
            await app.push_screen(screen)
            await pilot.pause()
            shown = [str(s.render()) for s in screen.query(Static)]
            assert text in shown
            body = " ".join(shown)
            assert all(want in body for want in (f"file {text}", f"({text} 1", f"log {text}"))


async def test_a_frame_that_cannot_be_drawn_does_not_stop_the_show(monkeypatch):
    from orq_arena.config import ArenaConfig
    from orq_arena.tui import app as app_mod

    cfg = ArenaConfig.model_validate(
        {
            "candidates": [{"model_id": "x/a"}, {"model_id": "x/b"}],
            "judges": ["x/j1", "x/j2"],
        }
    )

    async def _run(*, events, **_kw):
        await events.put(RoundVoided(match_id="M1", round_number=1, reason="boom"))
        await events.put(TournamentEnded(champion="a", elo={"a": 1.0}, battle_log_path="x.jsonl"))

    def _broken(self, reason):
        raise RuntimeError("[/cannot draw]")

    monkeypatch.setattr(app_mod, "run_tournament", _run)
    monkeypatch.setattr(FightScreen, "round_voided", _broken)
    app = app_mod.ArenaApp(cfg=cfg, prompts=[], battle_log_path="x.jsonl", auto_start=True)
    async with app.run_test(size=(120, 40)) as pilot:
        for _ in range(50):
            await pilot.pause(0.02)
            if isinstance(app.screen, LeaderboardScreen):
                break
        assert isinstance(app.screen, LeaderboardScreen)
        assert any("cannot draw" in n.message for n in app._notifications)
