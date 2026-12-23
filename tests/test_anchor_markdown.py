"""Raters judge what they see, so answers must not show up as raw markdown."""

import json
import shutil
import subprocess

import pytest

from orq_arena.anchor import _PAGE_JS

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def _md(text: str) -> str:
    """Run the page's own renderer, cut out of the page script."""
    js = _PAGE_JS[_PAGE_JS.index("function esc(") : _PAGE_JS.index("// left/right ->")]
    script = f"{js}\nprocess.stdout.write(md({json.dumps(text)}));"
    done = subprocess.run(
        ["node", "-"], input=script, capture_output=True, encoding="utf-8", timeout=10
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.parametrize(
    ("text", "html"),
    [
        pytest.param(
            "Intro:\n| A | **B** |\n|---|:-:|\n| 1 | x \\| y |\n\nafter",
            '<p>Intro:</p><div class="scroll"><table><thead><tr><th>A</th><th><b>B</b></th></tr>'
            "</thead><tbody><tr><td>1</td><td>x | y</td></tr></tbody></table></div><p>after</p>",
            id="table",
        ),
        pytest.param("a\n\n---\n\nb", "<p>a</p><hr><p>b</p>", id="rule"),
        pytest.param(
            "Why:\n- one\n- two",
            "<p>Why:</p><ul><li><p>one</p></li><li><p>two</p></li></ul>",
            id="bullets-right-under-text",
        ),
        pytest.param(
            "1. one\n   - in\n\n2. two\n\n   more",
            '<ol start="1"><li><p>one</p><ul><li><p>in</p></li></ul></li>'
            "<li><p>two</p><p>more</p></li></ol>",
            id="nested-and-spaced-list-stays-one-list",
        ),
        pytest.param(
            "1. one\n\ntext\n\n2. two",
            '<ol start="1"><li><p>one</p></li></ol><p>text</p>'
            '<ol start="2"><li><p>two</p></li></ol>',
            id="split-list-keeps-its-numbers",
        ),
        pytest.param(
            "```py\n# a | b\n- c\n```\n#### T",
            "<pre><code># a | b\n- c</code></pre><h6>T</h6>",
            id="code-is-left-alone",
        ),
        pytest.param("born in\n2019. Then", "<p>born in<br>2019. Then</p>", id="year-is-prose"),
        pytest.param(
            "| <img onerror=x> | b |\n|---|---|\n- <script>",
            '<div class="scroll"><table><thead><tr><th>&lt;img onerror=x&gt;</th><th>b</th></tr>'
            "</thead><tbody></tbody></table></div><ul><li><p>&lt;script&gt;</p></li></ul>",
            id="html-stays-escaped",
        ),
    ],
)
def test_answers_render_as_markdown(text, html):
    assert _md(text) == html


def test_odd_or_truncated_answers_do_not_hang_the_page():
    odd = "- |\n|---|\n-\n- \n* * *\n  - a\n- b\n 3) c\n#\n\t- x\n1. **Fo\n|\n```\nopen"
    assert "open</code></pre>" in _md(odd)
