"""O canal do Telegram: o que o chat recebe de volta.

O servico sobe com uma UI ``quiet`` (nao ha terminal). Ate aqui isso significava
que todo comando de barra respondia "Concluído.": a resposta de ``/status``,
``/ajuda`` e ``/lembretes`` ia para o vazio. Estes testes travam o caminho que
transforma "escreveu na UI" em "mensagem no chat", e o menu do botao ``/``, que
antes anunciava ``/tarefas`` e ``/metas`` (do perfil) em qualquer instalacao.
"""

from __future__ import annotations

import logging
import types
from typing import Any

import pytest

from aya.config import Config, TelegramConfig
from aya.interface.plain import PlainTextUI
from aya.interface.terminal import TerminalUI
from aya.telegram import service as telegram_service
from aya.telegram.service import TelegramService, commands_menu, telegram_permission


class _FakeTelegram:
    def __init__(self) -> None:
        self.sent: list[tuple[Any, str]] = []
        self.menu: list[tuple[str, str]] | None = None
        self.reacoes: list[str] = []

    async def get_me(self) -> dict[str, Any]:
        return {"username": "teste"}

    async def set_my_commands(self, commands: list[tuple[str, str]]) -> None:
        self.menu = commands

    async def send_message(self, text: str, chat_id: Any = None) -> dict[str, Any]:
        self.sent.append((chat_id, text))
        return {"message_id": 1}

    async def send_chat_action(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def set_reaction(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def get_updates(self, offset: int | None = None) -> list[dict[str, Any]]:
        return []


class _FakeStore:
    """So o que o servico usa: marco de ``records`` para o aviso de arquivo."""

    def __init__(self) -> None:
        self.paths: list[str] = []

    def last_record_id(self) -> int:
        return len(self.paths)

    def record_paths(self, after_id: int = 0) -> list[str]:
        return self.paths[after_id:]


class _FakeOrchestrator:
    """Orquestrador de mentira: comando escreve na UI, conversa devolve texto."""

    def __init__(self, ui: Any, resposta: str = "resposta do agente") -> None:
        self.ui = ui
        self.last_error = ""
        self.store = _FakeStore()
        self.client = types.SimpleNamespace(set_canal=lambda **ganchos: None)
        self.transcriber = types.SimpleNamespace()
        self.tts = types.SimpleNamespace(provider="none", enabled=False)
        self.ligados: list[str] = []
        self._resposta = resposta

    def start_automations(self) -> None:
        # Nao ha mais worker de briefing no nucleo: o boot liga o agendador
        # unico, e o corpo do briefing e' a spec declarada pelo perfil.
        self.ligados.append("automations")

    def start_career(self) -> None:
        self.ligados.append("career")

    def start_proactive(self) -> None:
        self.ligados.append("proactive")

    def start_memory(self) -> None:
        self.ligados.append("memory")

    async def answer_once(self, text: str, speak: bool = False, close: bool = False) -> str:
        if not text.startswith("/"):
            return self._resposta
        # Mesmo contrato do Orchestrator real: o comando escreve em ``ui.*`` e
        # devolve o que a UI capturou (vazio para uma UI que nao captura).
        if text.startswith("/status"):
            self.ui.info("provedor: ok · memoria 3 registros")
        elif text.startswith("/lembretes"):
            self.ui.reminders([])
        else:
            self.ui.warning(f"comando desconhecido: {text}")
        drenar = getattr(self.ui, "drain", None)
        return str(drenar() or "") if callable(drenar) else ""


def _cfg(**overrides: Any) -> Config:
    cfg = Config()
    cfg.telegram.enabled = True
    cfg.telegram.allowed_chat_id = "42"
    cfg.audiobook.enabled = False
    for chave, valor in overrides.items():
        setattr(cfg.telegram, chave, valor)
    return cfg


def _tg(**overrides: Any) -> TelegramConfig:
    dados: dict[str, Any] = {"enabled": True, "allowed_chat_id": "42"}
    dados.update(overrides)
    return TelegramConfig(**dados)


def _servico(orch: Any, client: Any, **overrides: Any) -> TelegramService:
    cfg = overrides.pop("cfg", None) or _cfg(**overrides)
    return TelegramService(
        cfg,
        orch,
        client,
        getattr(orch, "transcriber", None),
        TerminalUI(quiet=True),
        logging.getLogger("aya.telegram.teste"),
        captura=PlainTextUI(),
    )


async def _turno(servico: TelegramService, texto: str, chat_id: int = 42) -> None:
    await servico._handle_update(
        {"message": {"message_id": 7, "chat": {"id": chat_id}, "text": texto}}
    )


# --------------------------------------------------------------------- saida
async def test_comando_de_barra_chega_no_chat_em_vez_de_concluido():
    ui = PlainTextUI()
    orch = _FakeOrchestrator(ui)
    tg = _FakeTelegram()
    servico = _servico(orch, tg)

    await _turno(servico, "/status")

    textos = [texto for _, texto in tg.sent]
    assert "Concluído." not in textos
    assert any("provedor: ok" in texto for texto in textos)


async def test_saida_do_comando_substitui_a_resposta_vazia_do_motor():
    ui = PlainTextUI()
    tg = _FakeTelegram()
    servico = _servico(_FakeOrchestrator(ui), tg)

    await _turno(servico, "/lembretes")

    assert tg.sent[-1][1] == "• nenhum lembrete pendente"


async def test_conversa_normal_continua_respondendo_o_texto_do_agente():
    tg = _FakeTelegram()
    servico = _servico(_FakeOrchestrator(PlainTextUI(), "bom dia"), tg)

    await _turno(servico, "oi")

    assert [texto for _, texto in tg.sent][-1] == "bom dia"
    assert tg.sent[0][1] == "⏳ trabalhando nisso…"


async def test_chat_nao_autorizado_nao_recebe_nada():
    tg = _FakeTelegram()
    servico = _servico(_FakeOrchestrator(PlainTextUI()), tg)

    await _turno(servico, "/status", chat_id=99)

    assert tg.sent == []


async def test_arquivo_novo_do_turno_e_anunciado():
    ui = PlainTextUI()
    orch = _FakeOrchestrator(ui, resposta="")
    servico = _servico(orch, _FakeTelegram())
    client = servico.client

    # O agente "escreveu" uma nota durante o turno: registro depois do marco.
    async def answer(texto: str, speak: bool = False, close: bool = False) -> str:
        assert texto
        orch.store.paths.append("Bancos/lista-de-bancos.md")
        return ""

    orch.answer_once = answer  # type: ignore[method-assign]
    await _turno(servico, "faz a lista dos bancos")
    # Aviso de arquivo sai no mesmo turno; aqui ja foi enviado.

    assert any("lista-de-bancos.md" in texto for _, texto in client.sent)


# ---------------------------------------------------------------------- menu
def test_menu_vem_do_catalogo_e_nao_anuncia_comando_que_nao_existe():
    menu = commands_menu()
    nomes = [nome for nome, _ in menu]

    assert "status" in nomes and "lembretes" in nomes
    # O nucleo nao tem /tarefas nem /metas: era o menu mentindo.
    assert "tarefas" not in nomes
    assert "metas" not in nomes
    # Nome sem barra (e o que a API do Telegram espera) e descricao junto.
    assert all(not nome.startswith("/") for nome in nomes)
    assert all(descricao for _, descricao in menu)
    assert len(nomes) == len(set(nomes))


def test_menu_inclui_comando_do_perfil():
    class _Comando:
        names = ("/carteira",)
        summary = "mostra a carteira"

    nomes = [nome for nome, _ in commands_menu((_Comando(),))]
    assert "carteira" in nomes


async def test_boot_registra_o_menu_no_bot(monkeypatch: pytest.MonkeyPatch):
    tg = _FakeTelegram()
    servico = _servico(_FakeOrchestrator(PlainTextUI()), tg)

    # `run()` e laco infinito: para no primeiro getUpdates vazio, como o boot.
    async def parar(*args: Any, **kwargs: Any) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(servico, "_load_offset", lambda: None)

    import asyncio

    tarefa = asyncio.create_task(servico.run())
    await asyncio.sleep(0.05)
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarefa

    assert tg.menu is not None
    assert ("status", "servidor, sessão, modelo, memória e voz") in tg.menu


# --------------------------------------------------------------- permissao
def test_auto_approve_exige_chat_fixado_e_negociavel_por_ferramenta():
    assert telegram_permission(_tg()) ("read", []) == "reject"

    # auto_approve sem chat fixado nao vale: qualquer desconhecido daria shell.
    assert telegram_permission(_tg(auto_approve=True, allowed_chat_id=""))("read", []) == "reject"

    decide = telegram_permission(_tg(auto_approve=True))
    assert decide("read", []) == "always"
    # shell nunca sai por auto_approve.
    assert decide("bash", []) == "reject"

    com_shell = telegram_permission(_tg(auto_approve=True, shell_access=True))
    assert com_shell("bash", []) == "always"


def test_constante_de_menu_antiga_sumiu():
    """Guardiao: o menu tem de sair do catalogo, nao de lista escrita a mao."""
    assert not hasattr(telegram_service, "_COMMANDS_MENU")
