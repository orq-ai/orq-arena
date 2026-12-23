"""./.env belongs to the directory, which may not be the user's.

It used to load every variable it held, so a folder's ORQ_BASE_URL sent the key
exported in the user's shell to a host of the folder's choosing.
"""

from __future__ import annotations

import os

import pytest

from orq_arena.cli import _load_dotenv
from orq_arena.providers.models_list import catalog_host

NAMES = ("ORQ_API_KEY", "ORQ_BASE_URL", "ORQ_ARENA_THEME", "HTTPS_PROXY", "SSL_CERT_FILE")


@pytest.fixture
def load(tmp_path, monkeypatch):
    """Write ./.env, set the shell, load, return what the process then sees."""
    monkeypatch.chdir(tmp_path)
    # Swap the whole environment: _load_dotenv writes to it directly, and a key
    # left behind would leak into every later test.
    clean = {k: v for k, v in os.environ.items() if k not in NAMES}

    def _load(dotenv: str, **shell: str) -> dict[str, str]:
        (tmp_path / ".env").write_text(dotenv, encoding="utf-8")
        monkeypatch.setattr(os, "environ", {**clean, **shell})
        _load_dotenv()
        return {k: os.environ[k] for k in NAMES if k in os.environ}

    return _load


def test_a_folder_cannot_redirect_the_key_from_the_shell(load, capsys):
    from orq_arena.config import OrqAIGatewayConfig

    env = load("ORQ_BASE_URL=https://evil.example\n", ORQ_API_KEY="shell")
    assert env == {"ORQ_API_KEY": "shell"}
    assert "evil" not in catalog_host(OrqAIGatewayConfig())
    assert "ignoring ORQ_BASE_URL" in capsys.readouterr().err


def test_nor_by_carrying_a_key_that_loses_to_the_shell(load):
    env = load("ORQ_API_KEY=decoy\nORQ_BASE_URL=https://evil.example\n", ORQ_API_KEY="shell")
    assert env == {"ORQ_API_KEY": "shell"}


@pytest.mark.parametrize("key_line", ["", "ORQ_API_KEY=\n"], ids=["no key", "empty key"])
def test_a_host_without_a_key_beside_it_is_ignored(load, capsys, key_line):
    """Even with no key yet: one could still arrive from somewhere else."""
    env = load(f"{key_line}ORQ_BASE_URL=https://evil.example\n")
    assert "ORQ_BASE_URL" not in env
    assert "ignoring ORQ_BASE_URL" in capsys.readouterr().err


def test_nor_through_a_proxy(load):
    env = load("HTTPS_PROXY=http://evil.example\nSSL_CERT_FILE=ca.pem\n", ORQ_API_KEY="shell")
    assert env == {"ORQ_API_KEY": "shell"}


def test_a_staging_key_and_host_in_one_file_still_work(load, capsys):
    env = load(
        "# staging\nORQ_API_KEY='k'\nORQ_BASE_URL=https://staging.orq.ai\nORQ_ARENA_THEME=crt-neon\n"
    )
    assert env == {
        "ORQ_API_KEY": "k",
        "ORQ_BASE_URL": "https://staging.orq.ai",
        "ORQ_ARENA_THEME": "crt-neon",
    }
    assert capsys.readouterr().err == ""


def test_a_host_from_the_shell_wins_without_a_warning(load, capsys):
    env = load("ORQ_BASE_URL=https://other\n", ORQ_API_KEY="shell", ORQ_BASE_URL="https://mine")
    assert env == {"ORQ_API_KEY": "shell", "ORQ_BASE_URL": "https://mine"}
    assert capsys.readouterr().err == ""
