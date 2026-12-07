"""Permissao no `RemoteUI`: o cartao do web e a politica do canal.

O defeito que estes testes fixam: com o Telegram embutido no `aya serve`
(`[serve] telegram = true`), `cli_serve.py` instala `telegram_permission` como
`permission_callback`, e o `RemoteUI.permission` consultava o callback **antes**
de emitir o evento. Resultado: `emit("permission")` nunca saia, o cartao
"uma vez / sempre / recusar" do web nao era desenhado e a resposta era o
`reject` instantaneo da politica (`auto_approve = false`,
`shell_access = false`) -- a pessoa via "a Aya nao tem permissao" sem ter tido
a chance de aprovar.

A regra agora e' a inversa: o cliente remoto tem a primeira palavra; a politica
do canal so' decide quando nao ha' ninguem para desenhar o cartao ou quando
ninguem responde dentro de `permission_callback_grace`.
"""

from __future__ import annotations

import threading
import time

from aya.interface.remote import RemoteUI
from aya.interface.terminal import TerminalUI


def _politica(decisao: str = "always", chamadas: list[str] | None = None):
    """`permission_callback` de mentira que anota quem chamou."""

    def decide(tool: str, patterns: list[str]) -> str:
        if chamadas is not None:
            chamadas.append(tool)
        return decisao

    return decide


def _responder(ui: RemoteUI, request_id: str, decisao: str, espera: float = 0.3) -> None:
    """Responde o POST /permission assim que o pedido aparecer no stream."""
    def esperar() -> None:
        limite = time.monotonic() + espera
        while time.monotonic() < limite:
            for evento in ui.history:
                if evento.get("type") == "permission" and evento.get("request_id") == request_id:
                    ui.resolve_permission(request_id, decisao)
                    return
            time.sleep(0.005)

    threading.Thread(target=esperar, daemon=True).start()


# --------------------------------------------------------------------- sem canal


def test_terminal_quiet_recusa_por_padrao():
    ui = TerminalUI(quiet=True)
    assert ui.permission("write", ["a.txt"]) == "reject"


def test_remote_sem_cliente_e_sem_callback_nega_e_avisa():
    ui = RemoteUI()
    ui.permission_timeout = 0.05
    assert ui.permission("write", ["a.txt"], request_id="per_x") == "reject"
    tipos = [evento["type"] for evento in ui.history]
    assert "permission" in tipos
    assert "permission_timeout" in tipos


def test_remote_sem_request_id_nega_sem_evento_de_cartao():
    ui = RemoteUI()
    assert ui.permission("bash", ["rm -rf x"]) == "reject"
    tipos = [evento["type"] for evento in ui.history]
    assert tipos == ["permission_ignored"]


# -------------------------------------------------- cliente e canal no mesmo processo


def test_cartao_do_web_tem_prioridade_sobre_a_politica_do_telegram():
    """O caso do bug: sem isso o cartao nunca aparecia e tudo virava reject."""
    chamadas: list[str] = []
    ui = RemoteUI()
    ui.subscribe()  # ha' tela escutando (SSE assinado)
    ui.permission_callback = _politica("always", chamadas)
    _responder(ui, "per_one", "once")

    decisao = ui.permission("write", ["a.txt"], request_id="per_one")

    assert decisao == "once"
    assert chamadas == [], "a politica do canal nao pode decidir com cliente ativo"
    assert [e["type"] for e in ui.history].count("permission") == 1


def test_cliente_recusando_continua_recusando():
    """A politica nao pode 'salvar' uma recusa explicita da pessoa."""
    ui = RemoteUI()
    ui.subscribe()
    ui.permission_callback = _politica("always")
    _responder(ui, "per_no", "reject")

    assert ui.permission("bash", ["ls"], request_id="per_no") == "reject"


def test_cliente_que_nao_responde_cai_na_politica_do_canal():
    """Aba dormindo nao segura o turno pelos 300 s: passada a janela, o canal decide."""
    chamadas: list[str] = []
    ui = RemoteUI()
    ui.subscribe()
    ui.permission_callback_grace = 0.05
    ui.permission_callback = _politica("always", chamadas)

    decisao = ui.permission("write", ["a.txt"], request_id="per_mudo")

    assert decisao == "always"
    assert chamadas == ["write"]
    assert "permission_timeout" not in [e["type"] for e in ui.history]


def test_sem_tela_assinada_a_politica_decide_na_hora():
    """Canal unico (Telegram): nenhum cartao para desenhar, zero espera."""
    chamadas: list[str] = []
    ui = RemoteUI()
    ui.permission_callback_grace = 5.0
    ui.permission_callback = _politica("reject", chamadas)

    inicio = time.monotonic()
    decisao = ui.permission("write", ["a.txt"], request_id="per_sem_tela")

    assert decisao == "reject"
    assert chamadas == ["write"]
    assert time.monotonic() - inicio < 1.0
    # A tela nao pode ficar com um cartao pendente para algo ja' respondido.
    assert [e["type"] for e in ui.history] == ["permission_ignored"]


def test_politica_do_telegram_recusa_bash_sem_shell_access():
    """O lado da politica: `shell_access = false` nega bash mesmo com auto_approve."""
    from aya.config import Config
    from aya.telegram.service import telegram_permission

    cfg = Config()
    cfg.telegram.auto_approve = True
    cfg.telegram.allowed_chat_id = "123"
    cfg.telegram.shell_access = False
    decide = telegram_permission(cfg.telegram)

    assert decide("bash", ["ls"]) == "reject"
    assert decide("write", ["a.txt"]) == "reject"
    assert decide("ler_pendencia", ["x"]) == "always"

    cfg.telegram.shell_access = True
    assert telegram_permission(cfg.telegram)("bash", ["ls"]) == "always"
