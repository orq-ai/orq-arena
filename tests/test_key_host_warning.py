"""A YAML picked up from the folder cannot quietly choose who gets the key."""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from orq_arena.cli import cli

CONFIG = "candidates:\n  - model_id: p/a\n  - model_id: p/b\njudges: [p/j1, p/j2]\n"
ELSEWHERE = CONFIG + "gateway:\n  base_url: https://elsewhere.example/v1\n"


class _Reached(Exception):
    """The command got to its first request."""


@pytest.mark.parametrize(
    "argv", [["rejudge", "log.jsonl", "--judge", "p/j1"], ["refresh-catalog"]], ids=lambda a: a[0]
)
@pytest.mark.parametrize(
    ("config", "flags", "key", "warns"),
    [
        (ELSEWHERE, [], "k", True),
        (ELSEWHERE, ["--config", "orq_arena.yaml"], "k", False),
        (ELSEWHERE, [], "", False),
        (CONFIG, [], "k", False),
    ],
    ids=["default file", "named file", "no key", "orq router"],
)
def test_the_warning_comes_before_the_first_request(
    monkeypatch, tmp_path, argv, config, flags, key, warns
):
    async def _request(*_a, **_kw):
        raise _Reached

    monkeypatch.setattr("orq_arena.providers.models_list.fetch_catalog_covering", _request)
    monkeypatch.setattr("orq_arena.providers.models_list.fetch_chat_models", _request)
    monkeypatch.setenv("ORQ_API_KEY", key)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "orq_arena.yaml").write_text(config, encoding="utf-8")

    result = CliRunner().invoke(cli, [*argv, *flags])
    assert isinstance(result.exception, _Reached)
    assert ("elsewhere.example" in result.output) is warns
