"""A rejudge keeps every round it paid for.

One judge call that raised used to end the whole command, and the output was
only written at the end: 19 paid rounds and one failure left nothing on disk.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from click.testing import CliRunner
from evaluatorq import PairwiseComparison

import orq_arena.judging as judging_mod
from orq_arena import rejudge as rejudge_mod
from orq_arena.cli import cli
from orq_arena.data.schemas import BattleRecord

CONFIG = """
candidates:
  - model_id: p/a
  - model_id: p/b
judges: [p/j1, p/j2]
"""
N = 6


class _Jury:
    """Judges every round "A", except `bad`, where it raises `exc`."""

    def __init__(self, bad: str | None = None, exc: BaseException | None = None) -> None:
        self.bad, self.exc, self.calls = bad, exc, 0

    async def compare(self, *, question, **_kw):
        self.calls += 1
        if question == self.bad:
            assert self.exc is not None
            raise self.exc
        return PairwiseComparison(winner="A")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORQ_API_KEY", "test")
    (tmp_path / "arena.yaml").write_text(CONFIG, encoding="utf-8")
    (tmp_path / "battles.jsonl").write_text(
        "".join(
            BattleRecord(
                prompt_hash=f"h{i}",
                prompt_text=f"q{i}",
                model_a="a",
                model_b="b",
                model_a_id="p/a",
                model_b_id="p/b",
                response_a="ra",
                response_b="rb",
                majority_verdict="B",
                match_id="m1",
                round_number=i,
            ).model_dump_json()
            + "\n"
            for i in range(N)
        ),
        encoding="utf-8",
    )

    async def _catalog(_gw, _ids):
        return {}, set()

    async def _ok(*_a, **_kw):
        return True, ""

    monkeypatch.setattr("orq_arena.providers.models_list.fetch_catalog_covering", _catalog)
    monkeypatch.setattr("orq_arena.providers.credentials.verify_credential", _ok)
    monkeypatch.setattr(rejudge_mod, "OrqGateway", lambda cfg: SimpleNamespace(client=object()))
    return tmp_path


def _rejudge(monkeypatch, jury, *judges, output="out.jsonl"):
    monkeypatch.setattr(judging_mod, "llm_jury_pairwise", lambda **_kw: jury)
    args = ["rejudge", "battles.jsonl", "--config", "arena.yaml", "--output", output]
    args += ["--concurrency", "1"]
    for j in judges or ("p/j1",):
        args += ["--judge", j]
    return CliRunner().invoke(cli, args)


def _rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_one_failed_round_is_voided_and_the_rest_are_kept(project, monkeypatch):
    result = _rejudge(monkeypatch, _Jury("q2", RuntimeError("boom")))

    assert result.exit_code == 0, result.output
    rows = _rows(project / "out.jsonl")
    assert [r["prompt_text"] for r in rows] == [f"q{i}" for i in range(N)]
    assert [r["winner"] for r in rows] == ["a", "a", "void", "a", "a", "a"]
    assert rows[2]["error"] == "jury failed: boom"
    assert rows[2]["majority_verdict"] == "inconclusive"
    assert "1 of 6 rounds voided" in result.output and "boom" in result.output
    assert not (project / "out.jsonl.partial").exists()


@pytest.mark.parametrize("output", ["out.jsonl", "battles.jsonl"])
def test_an_interrupted_rejudge_leaves_its_paid_rounds_and_the_output_alone(
    project, monkeypatch, output
):
    """Also when --output is the source log, which must survive the interrupt."""
    before = (project / "battles.jsonl").read_text(encoding="utf-8")
    result = _rejudge(monkeypatch, _Jury("q4", KeyboardInterrupt()), output=output)

    assert result.exit_code == 1
    partial = project / f"{output}.partial"
    assert [r["prompt_text"] for r in _rows(partial)] == ["q0", "q1", "q2", "q3"]
    assert partial.name in result.output
    assert (project / "battles.jsonl").read_text(encoding="utf-8") == before
    assert not (project / "out.jsonl").exists()


def test_a_panel_of_contestants_stops_before_the_first_judge_call(project, monkeypatch):
    """A setup mistake is not a failed round: it must not be voided 6 times over."""
    jury = _Jury()
    result = _rejudge(monkeypatch, jury, "p/a", "p/b")

    assert result.exit_code == 1
    assert "every judge is a contestant" in f"{result.exception} {result.output}"
    assert jury.calls == 0
    assert not (project / "out.jsonl.partial").exists()


@pytest.mark.parametrize("output", ["battles.jsonl", "./sub/../battles.jsonl"])
def test_a_voided_round_never_overwrites_the_source_log(project, monkeypatch, output):
    """Later reads skip voided rows, so the recorded verdict would be gone for good."""
    (project / "sub").mkdir()
    before = (project / "battles.jsonl").read_text(encoding="utf-8")
    result = _rejudge(monkeypatch, _Jury("q2", RuntimeError("boom")), output=output)

    assert result.exit_code == 1
    assert (project / "battles.jsonl").read_text(encoding="utf-8") == before
    assert [r["winner"] for r in _rows(project / "battles.jsonl.partial")].count("void") == 1
    assert "left as it was" in result.output and "battles.jsonl.partial" in result.output


def test_a_clean_rejudge_may_replace_the_source_log(project, monkeypatch):
    result = _rejudge(monkeypatch, _Jury(), output="battles.jsonl")

    assert result.exit_code == 0, result.output
    assert {r["winner"] for r in _rows(project / "battles.jsonl")} == {"a"}


def test_a_voided_round_is_counted_as_voided_not_as_changed(project, monkeypatch):
    monkeypatch.setattr(
        judging_mod, "llm_jury_pairwise", lambda **_kw: _Jury("q2", RuntimeError("boom"))
    )
    args = "rejudge battles.jsonl --config arena.yaml --judge p/j1 --report-json r.json"
    result = CliRunner().invoke(cli, args.split())

    assert result.exit_code == 0, result.output
    report = json.loads((project / "r.json").read_text(encoding="utf-8"))
    assert (report["voided"], report["changed_verdicts"]) == (1, N - 1)
