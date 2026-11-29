import re
from pathlib import Path

from audience import demo

README = Path(__file__).parent.parent / "README.md"


def test_every_readme_demo_excerpt_appears_verbatim_in_a_fresh_run(capsys):
    demo.main([])
    out = capsys.readouterr().out
    excerpts = re.findall(r"<!-- demo-excerpt -->\n```text\n(.*?)```", README.read_text(), re.S)
    assert len(excerpts) == 3
    for excerpt in excerpts:
        assert excerpt in out, excerpt.splitlines()[0]
