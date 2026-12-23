"""Post-run battle browser, step through every judged round.

Pushed from the leaderboard via ``B``. One round per page: prompt, both
responses, every judge's reconciled vote with flip/abstain badges and
reasoning, damage and HP deltas. The trust feature: spot-check the jury
before you believe the leaderboard.
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.content import Content
from textual.screen import Screen
from textual.widgets import Static

from ...data.schemas import BattleRecord
from ...judging import judge_labels, vote_probabilities

_VOTE_COLOR = {"A": "$accent", "B": "$primary", "tie": "#ffd54d"}


class BattleBrowserScreen(Screen):
    """Arrow-key pager over ``battles.jsonl`` records."""

    BINDINGS = [
        Binding("left,k", "prev", "Prev"),
        Binding("right,j,space", "next", "Next"),
        Binding("escape,b,q", "close", "Back"),
        ("s", "shot", "Screenshot"),
    ]

    DEFAULT_CSS = """
    BattleBrowserScreen { background: $surface; }
    BattleBrowserScreen #header {
        height: 2; padding: 0 2; background: $panel-darken-2;
        border-bottom: solid $accent;
    }
    BattleBrowserScreen #body { padding: 0 2; height: 1fr; }
    BattleBrowserScreen .block { margin-top: 1; }
    BattleBrowserScreen #responses { layout: grid; grid-size: 2; grid-gutter: 1; height: auto; }
    BattleBrowserScreen .resp { border: round $primary; padding: 0 1; height: auto; max-height: 18; }
    BattleBrowserScreen #resp-a { border: round $accent; }
    BattleBrowserScreen #resp-b { border: round $primary; }
    BattleBrowserScreen #hint { height: 1; padding: 0 2; color: $text-muted; }
    """

    def __init__(self, records: list[BattleRecord], **kwargs) -> None:
        super().__init__(**kwargs)
        self._records = records
        self._idx = 0
        self._labels = judge_labels(
            [str(v.get("model", "?")) for r in records for v in r.judge_votes]
        )
        self._header = Static("", markup=True)
        self._prompt = Static("", classes="block", markup=True)
        self._resp_a = Static("", id="resp-a", classes="resp", markup=False)
        self._resp_b = Static("", id="resp-b", classes="resp", markup=False)
        self._judges = Static("", classes="block", markup=True)
        self._outcome = Static("", classes="block", markup=True)

    def compose(self) -> ComposeResult:
        yield self._header
        with VerticalScroll(id="body"):
            yield self._prompt
            with Horizontal(id="responses"):
                yield self._resp_a
                yield self._resp_b
            yield self._judges
            yield self._outcome
        yield Static("←/→ page · ESC back · s screenshot", id="hint")

    def on_mount(self) -> None:
        self._show()

    def _show(self) -> None:
        if not self._records:
            self._header.update("[dim]no judged rounds in the log[/dim]")
            return
        r = self._records[self._idx]
        self._header.update(
            Content.from_markup(
                f"[b]ROUND {self._idx + 1}/{len(self._records)}[/b]   "
                f"[dim]$match · round {r.round_number} · category $category[/dim]",
                match=r.match_id,
                category=r.prompt_category or "-",
            )
        )
        # Recorded text goes in as variables. textual's escape() lets some of it
        # through as tags ('[/', '[foo="'), which raises.
        self._prompt.update(
            Content.from_markup("[b]PROMPT[/b]\n$prompt", prompt=r.prompt_text[:600])
        )
        self._resp_a.update(f"A · {r.model_a}\n\n{r.response_a[:1500]}")
        self._resp_b.update(f"B · {r.model_b}\n\n{r.response_b[:1500]}")

        lines = [Content.from_markup("[b]THE JURY[/b]")]
        for v in r.judge_votes:
            name = self._labels[str(v.get("model", "?"))]
            vote = v.get("vote")
            color = _VOTE_COLOR.get(str(vote), "red")
            badge = ""
            if v.get("flipped"):
                badge = " [red]⚖ flipped, vote thrown out[/red]"
            if v.get("replacement"):
                badge += " [dim](stand-in)[/dim]"
            probs = vote_probabilities(v)
            if probs is not None:
                detail = f"   A {probs['A']:.0%} · B {probs['B']:.0%} · tie {probs['tie']:.0%}"
                reason = ""
            else:
                detail = ""
                reason = str(v.get("explanation") or "")[:220]
            lines.append(
                Content.from_markup(
                    f"  [b {color}]$name → {vote or 'abstain'}[/]{detail}{badge}"
                    + ("\n    [dim]$reason[/dim]" if reason else ""),
                    name=name,
                    reason=reason,
                )
            )
        self._judges.update(Content("\n").join(lines))

        if r.error:
            outcome = Content.from_markup(
                "[yellow]⚠ round void, $error[/yellow]", error=r.error[:160]
            )
        else:
            outcome = Content.from_markup(
                f"verdict [b]{r.majority_verdict}[/b] → winner [b]$winner[/b]"
                f"   [dim]tokens {r.tokens_a_out}/{r.tokens_b_out}"
                + (
                    f" · 🧠 {r.tokens_a_reasoning}/{r.tokens_b_reasoning}"
                    if r.tokens_a_reasoning or r.tokens_b_reasoning
                    else ""
                )
                + "[/dim]",
                winner=r.winner,
            )
        self._outcome.update(outcome)
        self.query_one("#body", VerticalScroll).scroll_home(animate=False)

    def action_prev(self) -> None:
        if self._records:
            self._idx = (self._idx - 1) % len(self._records)
            self._show()

    def action_next(self) -> None:
        if self._records:
            self._idx = (self._idx + 1) % len(self._records)
            self._show()

    def action_close(self) -> None:
        self.app.pop_screen()

    def action_shot(self) -> None:
        path = self.app.save_screenshot()
        self.notify(f"saved {path}")
