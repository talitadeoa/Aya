from __future__ import annotations

from aya.interface.markdown_text import strip_markdown


def test_strip_markdown_headers_and_emphasis():
    text = "# Título\n\nAqui está **forte** e _ênis_ e ~~riscado~~."
    clean = strip_markdown(text)
    assert "#" not in clean
    assert "**" not in clean
    assert "~~" not in clean
    assert "forte" in clean
    assert "Título" in clean


def test_strip_markdown_code_and_fences():
    text = "Use `print()` agora.\n```python\nprint('oi')\n```\nFim."
    clean = strip_markdown(text)
    assert "`" not in clean
    assert "```" not in clean
    assert "print()" in clean
    assert "Fim." in clean


