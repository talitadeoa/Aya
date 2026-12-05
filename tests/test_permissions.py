from __future__ import annotations

from aya.interface.terminal import TerminalUI


def test_terminal_quiet_recusa_por_padrao():
    ui = TerminalUI(quiet=True)
    assert ui.permission("write", ["a.txt"]) == "reject"


