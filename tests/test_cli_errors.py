"""A missing config YAML is a clean CLI error, never a traceback."""

from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from orq_arena.cli import cli


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "-y", "--config", "missing.yaml"],
        ["pool", "--config", "missing.yaml"],
        # `report` errors on the missing log first now, which is still the
        # clean-error contract this test is about.
        ["report", "whatever.jsonl"],
    ],
)
def test_missing_config_is_a_clean_error(monkeypatch, tmp_path, argv):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, argv)
    assert result.exit_code != 0
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "not found" in result.output


@pytest.mark.parametrize("argv", [["run", "-y"], ["pool"]])
def test_config_is_required(monkeypatch, tmp_path, argv):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, argv)
    assert result.exit_code != 0
    assert "--config" in result.output


def test_report_without_a_manifest_or_a_config_is_a_clean_error(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "battles.jsonl").write_text(
        '{"prompt_hash":"h","prompt_text":"p","model_a":"a","model_b":"b"}\n', encoding="utf-8"
    )
    result = CliRunner().invoke(cli, ["report", "battles.jsonl"])
    assert result.exit_code != 0
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "pass --config" in result.output


def test_list_models_json_is_parseable(tmp_path, monkeypatch):
    import json
    from pathlib import Path

    yaml = Path("orq_arena.yaml").resolve()
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["pool", "--config", str(yaml), "--json"])
    assert result.exit_code == 0, result.output
    pool = json.loads(result.stdout)
    assert pool and {"seed", "name", "model_id"} <= set(pool[0])


def test_run_without_yes_fails_fast_on_non_tty(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # The --yes gate fires before the config is ever read, so the file
    # named here doesn't need to exist.
    result = CliRunner().invoke(cli, ["run", "--config", "any.yaml"])
    assert result.exit_code != 0
    assert "pass --yes" in result.output


_CONFIG = "candidates:\n  - model_id: p/a\n  - model_id: p/b\njudges: [p/j1, p/j2]\n"
_ROUND = (
    '{"prompt_hash":"h","prompt_text":"p","model_a":"a","model_b":"b","model_a_id":"p/a",'
    '"model_b_id":"p/b","response_a":"ra","response_b":"rb","majority_verdict":"A"}\n'
)
_RUN = ["run", "-y", "--config", "ok.yaml", "--prompts"]
_REJUDGE = ["rejudge", "--config", "ok.yaml", "--judge"]


@pytest.mark.parametrize(
    ("argv", "says"),
    [
        (["pool", "--config", "bad.yaml"], "bad.yaml is not valid YAML"),
        (["pool", "--config", "."], "cannot read ."),
        (["pool", "--config", "binary.jsonl"], "binary.jsonl is not a UTF-8 text file"),
        ([*_RUN, "missing.jsonl"], "missing.jsonl not found"),
        ([*_RUN, "bad.jsonl"], "bad.jsonl:2: not valid JSON"),
        ([*_RUN, "list.jsonl"], "list.jsonl:1: expected a JSON object, got list"),
        ([*_RUN, "blank.jsonl"], "blank.jsonl has no prompts"),
        ([*_RUN, "binary.jsonl"], "not a UTF-8 text file"),
        ([*_RUN, "."], "cannot read ."),
        ([*_RUN, "orq:some-dataset"], "ORQ_API_KEY is not set"),
        ([*_RUN, "prompts.jsonl"], "ORQ_API_KEY is not set"),
        ([*_REJUDGE, "p/j1", "missing.jsonl"], "missing.jsonl not found"),
        ([*_REJUDGE, "p/j1", "bad.jsonl"], "bad.jsonl:1: not a battle record, prompt_hash"),
        ([*_REJUDGE, "p/j1", "log.jsonl"], "ORQ_API_KEY is not set"),
        (["rejudge", "--compare", "bad.jsonl"], "bad.jsonl: not valid JSON"),
        (["report", "bad.jsonl"], "bad.jsonl:1: not a battle record"),
        (["annotate", "bad.jsonl"], "bad.jsonl:1: not a battle record"),
        (["anchor", "bad.jsonl", "log.jsonl"], "bad.jsonl:1: not a battle record"),
        (["anchor", "log.jsonl", "bad.jsonl"], "bad.jsonl: not valid JSON"),
    ],
)
def test_a_mistake_in_the_input_is_one_error_line(monkeypatch, tmp_path, argv, says):
    async def _nothing(*_a, **_kw):
        return {}

    async def _no_entries(*_a, **_kw):
        return {}, set()

    monkeypatch.setattr("orq_arena.providers.models_list.fetch_price_map", _nothing)
    monkeypatch.setattr("orq_arena.providers.models_list.fetch_catalog_covering", _no_entries)
    monkeypatch.delenv("ORQ_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    for name, text in {
        "ok.yaml": _CONFIG,
        "bad.yaml": "candidates: [unclosed\n",
        "prompts.jsonl": '{"prompt": "hi"}\n',
        "bad.jsonl": '{"prompt": "hi"}\n{oops\n',
        "list.jsonl": "[1]\n",
        "blank.jsonl": '\n{"category": "x"}\n',
        "log.jsonl": _ROUND,
    }.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "binary.jsonl").write_bytes(b"\xff\xfe\x00")

    result = CliRunner().invoke(cli, argv)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert "Error: " in result.output
    assert says in result.output


def test_a_panel_made_only_of_contestants_is_one_error_line(monkeypatch, tmp_path):
    async def _no_entries(*_a, **_kw):
        return {}, set()

    async def _ok(*_a, **_kw):
        return True, ""

    monkeypatch.setattr("orq_arena.providers.models_list.fetch_catalog_covering", _no_entries)
    monkeypatch.setattr("orq_arena.providers.credentials.verify_credential", _ok)
    monkeypatch.setattr("orq_arena.rejudge.OrqGateway", lambda _cfg: SimpleNamespace(client=None))
    monkeypatch.setenv("ORQ_API_KEY", "k")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ok.yaml").write_text(_CONFIG, encoding="utf-8")
    (tmp_path / "log.jsonl").write_text(_ROUND, encoding="utf-8")

    result = CliRunner().invoke(cli, [*_REJUDGE, "p/a", "log.jsonl"])
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert "Error: every judge is a contestant in ['p/a', 'p/b']" in result.output


def test_a_bug_still_tracebacks(monkeypatch, tmp_path):
    """Only a UserError is folded into one line; hiding a bug would help nobody."""

    def _bug(_path):
        raise ValueError("a bug")

    monkeypatch.setattr("orq_arena.cli.load_config", _bug)
    result = CliRunner().invoke(cli, ["pool", "--config", "x.yaml"])
    assert isinstance(result.exception, ValueError)
