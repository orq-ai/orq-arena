"""A log or manifest from someone else cannot inject markup or links."""

from orq_arena.report import build_report_html, write_report
from tests.test_report import CFG, MANIFEST, REPORT, _record


def test_a_hostile_manifest_and_log_cannot_inject_markup(tmp_path):
    """You may be rendering a run someone else sent you."""
    evil = "<img src=x onerror=alert(1)>"
    records = [_record("A"), _record("B")]
    for r in records:
        r.model_a = r.model_b = evil
        r.prompt_text = r.response_a = r.response_b = evil
        r.judge_votes[0] |= {"model": evil, "explanation": evil}
    fields = ("tournament_id", "config_sha256", "prompts_sha256", "prompt_count", "seed")
    manifest = MANIFEST | dict.fromkeys((*fields, "evaluatorq_version"), evil)
    manifest |= {"judges": [evil, "prov/judge-2"], "preflight": {"family_overlaps": [evil]}}
    manifest["dataset"] = {"id": evil, "name": evil, "url": "javascript:alert(1)"}
    out = tmp_path / "battles.report.html"
    rounds = write_report(
        cfg=CFG,
        records=records,
        elo={evil: 1100.0, "model-b": 900.0},
        report=REPORT | {"by_model_names": {evil: evil}},
        manifest=manifest,
        out=out,
        prices={"prov/model-a": (1.0, 1.0)},
    )
    summary = out.read_text(encoding="utf-8")
    assert "Unpriced in the catalog and excluded" in summary  # that line was one of the holes
    for page in (summary, rounds.read_text(encoding="utf-8")):
        assert "<img" not in page and "javascript:" not in page
        assert "default-src 'none'" in page and "script-src" not in page


def test_dataset_link_is_kept_for_web_addresses():
    html = build_report_html(
        cfg=CFG,
        records=[_record("A")],
        elo={"model-a": 1050.0, "model-b": 950.0},
        report=REPORT,
        manifest=MANIFEST | {"dataset": {"id": "d1", "url": "https://my.orq.ai/datasets/d1"}},
    )
    assert "href='https://my.orq.ai/datasets/d1'" in html
