"""Edicao das pendencias pelo chat: o caminho que muda a tela sem o modelo.

Tres pecas, cada uma testada aqui:

* ``parse_pending_intent`` (o atalho de conversa) — a frase vira acao;
* ``PendenciasService.pending_edit`` — a acao vira escrita (banco + `.md`) e
  **avisa a tela** pelo canal `backlog`;
* as rotas ``/pendencias/edit`` e ``/pendencias/project/remove`` — o card e o
  chat usam o mesmo corpo.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from aya.controller.intents import parse_pending_intent
from aya.controller.pendencias import PendenciasService
from aya.memory.store import MemoryStore
from aya.pendencias import markdown


@pytest.fixture
def motor(tmp_path: Path):
    """Servico de pendencias com uma pasta de fontes em `tmp_path`."""
    from aya.config import Config as _Config

    pasta = tmp_path / "pendencias"
    cfg = _Config.load(
        config_path=tmp_path / "config.toml",
        env={"AYA_DATA_DIR": str(tmp_path / "data")},
    )
    cfg.extras = {
        **(cfg.extras or {}),
        "pendencias": {"enabled": True, "fontes": [str(pasta)]},
    }
    store = MemoryStore(tmp_path / "aya.db")
    servico = PendenciasService(cfg, store, directory=tmp_path)
    eventos: list[tuple[str, dict[str, Any]]] = []
    servico.set_watch(lambda tipo, dados: eventos.append((tipo, dict(dados))))
    servico.eventos = eventos  # type: ignore[attr-defined]
    yield servico
    store.close()


# ------------------------------------------------------------- o parser ---


@pytest.mark.parametrize(
    ("frase", "acao", "id", "texto", "projeto"),
    [
        ("apaga a pendencia 12", "remove", 12, "", ""),
        ("remove o item #7", "remove", 7, "", ""),
        ("exclui a tarefa comprar leite", "remove", 0, "comprar leite", ""),
        ("conclui a tarefa #3", "done", 3, "", ""),
        ("conclui a #9", "done", 9, "", ""),
        ("marca como feito a #4", "done", 4, "", ""),
        ("cria a pendencia de comprar cafe", "add", 0, "comprar cafe", ""),
        ("adiciona a tarefa pintar a sala", "add", 0, "pintar a sala", ""),
        (
            "adiciona a pendencia comprar cafe no projeto site",
            "add",
            0,
            "comprar cafe",
            "site",
        ),
        ("cria o projeto site", "project_add", 0, "", "site"),
        ("cria o projeto site para vender cursos", "project_add", 0, "", "site"),
        ("apaga o projeto blog", "project_remove", 0, "", "blog"),
    ],
)
def test_a_frase_vira_acao(frase, acao, id, texto, projeto):
    pedido = parse_pending_intent(frase)
    assert pedido is not None, frase
    assert pedido.action == acao
    assert pedido.id == id
    assert pedido.texto == texto
    assert pedido.projeto == projeto


@pytest.mark.parametrize(
    "frase",
    [
        "limpa as pendencias",  # vago: precisa de conversa, nao de atalho
        "apaga o arquivo foo.py",  # e' o bash/write, nao a colecao
        "marca uma reuniao amanha",  # "marca" ambiguo, sem substantivo
        "me lembre de estudar as 9h",  # outro atalho, nao este
        "",
    ],
)
def test_frase_fora_do_escopo_volta_para_o_modelo(frase):
    assert parse_pending_intent(frase) is None


# ------------------------------------------------------------- o servico ---


def test_add_grava_no_md_e_no_banco_sem_duplicar(motor):
    motor.pending_edit("project_add", projeto="site")
    resultado = motor.pending_edit("add", texto="comprar cafe", projeto="site")
    assert resultado["item"]["id"] == 1
    arquivo = Path(motor.directory) / "pendencias" / "site.md"
    assert "comprar cafe" in arquivo.read_text(encoding="utf-8")
    # A sincronizacao Le o arquivo que a propria Aya escreveu: o item nao pode
    # virar dois (um do chat, outro do arquivo).
    motor.sync()
    itens = [item for g in motor.snapshot()["groups"] for item in g["items"]]
    assert [(item["id"], item["source"]) for item in itens] == [(1, "agenda")]


def test_concluir_fecha_o_md(motor):
    motor.pending_edit("project_add", projeto="site")
    motor.pending_edit("add", texto="comprar cafe", projeto="site")
    motor.pending_edit("done", id=1)
    arquivo = Path(motor.directory) / "pendencias" / "site.md"
    assert "[x]" in arquivo.read_text(encoding="utf-8")


def test_remover_sai_do_md_e_do_banco_e_nao_volta(motor):
    motor.pending_edit("project_add", projeto="site")
    motor.pending_edit("add", texto="comprar cafe", projeto="site")
    motor.sync()
    assert motor.pending_edit("remove", id=1)["ok"] is True
    arquivo = Path(motor.directory) / "pendencias" / "site.md"
    assert "comprar cafe" not in arquivo.read_text(encoding="utf-8")
    motor.sync()
    assert [i for g in motor.snapshot()["groups"] for i in g["items"]] == []


def test_remover_por_texto_recusa_ambiguidade(motor):
    motor.pending_edit("project_add", projeto="site")
    # Dois itens com o mesmo texto em projetos diferentes: a tela mostra o
    # mesmo titulo duas vezes e o texto sozinho nao diz qual apagar.
    servico = motor.facade().service()
    servico.add_chat_item("revisar", project="site")
    servico.add_chat_item("revisar", project="outro")
    with pytest.raises(ValueError, match="mais de uma"):
        motor.pending_edit("remove", texto="revisar")


def test_apagar_projeto_leva_itens_e_arquivo_para_o_lixo(motor):
    motor.pending_edit("project_add", projeto="site", descricao="vender cursos")
    motor.pending_edit("add", texto="comprar cafe", projeto="site")
    motor.sync()
    resultado = motor.pending_edit("project_remove", projeto="site")
    assert resultado["ok"] is True
    assert resultado["result"]["items"] >= 1
    assert not (Path(motor.directory) / "pendencias" / "site.md").exists()
    lixo = list((Path(motor.directory) / "data" / "pendencias-trash").rglob("site.md"))
    assert lixo, "o .md apagado tem de ficar recuperavel"
    assert motor.snapshot()["groups"] == []


def test_apagar_projeto_desconhecido_e_erro(motor):
    with pytest.raises(KeyError):
        motor.pending_edit("project_remove", projeto="nao-existe")


def test_o_projeto_novo_chega_no_toml(motor):
    motor.pending_edit("project_add", projeto="Mobi", descricao="app de leitura")
    texto = (Path(motor.directory) / "config.toml").read_text(encoding="utf-8")
    assert "[[pendencias.projetos]]" in texto
    assert 'nome = "Mobi"' in texto


# --------------------------------------------------------------- eventos ---


def test_cada_escrita_avisa_a_tela_no_canal_backlog(motor):
    motor.pending_edit("add", texto="x")
    motor.pending_edit("done", id=1)
    motor.pending_edit("remove", id=1)
    eventos = motor.eventos  # type: ignore[attr-defined]
    assert [tipo for tipo, _ in eventos] == ["backlog", "backlog", "backlog"]
    acoes = [dados.get("event") for _, dados in eventos]
    assert acoes == ["added", "done", "removed"]
    assert eventos[0][1]["id"] == "1"


def test_acao_desconhecida_falha_com_a_lista(motor):
    with pytest.raises(ValueError, match="acao desconhecida"):
        motor.pending_edit("explodir")


def test_markdown_aceita_o_comentario_invisivel(tmp_path):
    """O `.md` que a Aya escreve usa `<!-- aya:N -->`; fechar/apagar acha nele."""
    arquivo = tmp_path / "site.md"
    arquivo.write_text("# site\n- [ ] item <!-- aya:9 -->\n", encoding="utf-8")
    assert markdown.marcar_concluido(arquivo, 9) is True
    assert "[x]" in arquivo.read_text(encoding="utf-8")
    assert markdown.remover_item(arquivo, 9) is True
    assert "item" not in arquivo.read_text(encoding="utf-8")


# ---------------------------------------------------------------- as rotas ---


def _servidor(tmp_path):
    """Servidor de teste com um alvo falso que registra o que foi pedido."""
    from aya.interface.remote import RemoteUI
    from aya.serve.server import ServeServer

    class Alvo:
        def __init__(self) -> None:
            self.pedidos: list[tuple[str, Any]] = []

        # contrato minimo do transporte
        def health(self):
            return {"model": "fake"}

        def sessions(self):
            return []

        def models(self):
            return []

        def switch_model(self, slug):
            return []

        def search(self, query, limit=8):
            return []

        def turn(self, text):
            return "r1"

        def decide(self, request_id, decision):
            return None

        def abort(self):
            return None

        def run_awaitable(self, aguardavel, timeout=60.0):
            return aguardavel

        def pendencias_edit(self, action: str, **campos: Any):
            self.pedidos.append((action, campos))
            if action == "remove" and not campos.get("id"):
                raise ValueError("informe o id")
            return {"ok": True, "action": action}

        def pendencias_remove_project(self, projeto: str):
            self.pedidos.append(("project_remove", projeto))
            if projeto == "sumido":
                raise KeyError(projeto)
            return {"ok": True, "project": projeto, "items": 2}

    alvo = Alvo()
    servidor = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)  # type: ignore[arg-type]
    return servidor, alvo


def test_rota_edit_despacha_a_acao(tmp_path):
    from tests.http_de_teste import pedir

    servidor, alvo = _servidor(tmp_path)
    base = servidor.start()
    try:
        resposta = pedir(
            base, "POST", "/pendencias/edit",
            {"action": "done", "id": 12},
        )
        assert resposta.status == 200
        assert resposta.corpo["action"] == "done"
        assert alvo.pedidos == [("done", {"id": 12})]
    finally:
        servidor.shutdown()


def test_rota_edit_recusa_remove_sem_alvo(tmp_path):
    from tests.http_de_teste import pedir

    servidor, alvo = _servidor(tmp_path)
    base = servidor.start()
    try:
        resposta = pedir(base, "POST", "/pendencias/edit", {"action": "remove"})
        assert resposta.status == 400
        assert resposta.corpo["error"] == "missing_id"
        assert alvo.pedidos == []
    finally:
        servidor.shutdown()


def test_rota_project_remove_e_o_alias_backlog(tmp_path):
    from tests.http_de_teste import pedir

    servidor, alvo = _servidor(tmp_path)
    base = servidor.start()
    try:
        resposta = pedir(
            base, "POST", "/pendencias/project/remove", {"project": "blog"}
        )
        assert resposta.status == 200
        assert resposta.corpo["items"] == 2
        # O alias antigo serve a MESMA rota (`ROTAS_ALIAS`).
        alias = pedir(base, "POST", "/backlog/project/remove", {"project": "blog"})
        assert alias.status == 200
        assert alvo.pedidos == [("project_remove", "blog"), ("project_remove", "blog")]
    finally:
        servidor.shutdown()


def test_rota_project_remove_desconhecido_e_404(tmp_path):
    from tests.http_de_teste import pedir

    servidor, _ = _servidor(tmp_path)
    base = servidor.start()
    try:
        resposta = pedir(
            base, "POST", "/pendencias/project/remove", {"project": "sumido"}
        )
        assert resposta.status == 404
    finally:
        servidor.shutdown()


# ------------------------------------------------- o atalho no turno ---


def test_o_turno_responde_sem_chamar_o_modelo(motor):
    """O atalho roda no mixin, sem modelo e sem tela intermediaria."""
    from aya.controller.registration import RegistrationMixin

    class Turno:
        pendencias = motor

        def __init__(self) -> None:
            self.falado: list[str] = []
            self.avisos: list[tuple[str, str]] = []

        def ui_aviso(self, nivel: str, texto: str) -> None:
            self.avisos.append((nivel, texto))

        async def _speak(self, texto: str) -> None:
            self.falado.append(texto)

    turno = Turno()
    turno._pending_kwargs = lambda pedido: RegistrationMixin._pending_kwargs(pedido)  # type: ignore[attr-defined]
    # `_handle_pending` so' usa `self.pendencias`, `self.ui` e `self._speak`:
    # chamar o corpo do mixin num objeto minimo prova o caminho sem montar o
    # motor inteiro (`_dispatch` escolhe este metodo antes de `_handle_task`).
    class UI:
        success = lambda _self, texto: turno.ui_aviso("success", texto)  # noqa: E731
        warning = lambda _self, texto: turno.ui_aviso("warning", texto)  # noqa: E731

    turno.ui = UI()
    pedido = parse_pending_intent("cria a pendencia de comprar cafe")
    assert pedido is not None
    mensagem = asyncio.run(RegistrationMixin._handle_pending(turno, pedido))  # type: ignore[arg-type]
    assert "anotada" in mensagem
    assert "#1" in mensagem
    assert turno.avisos == [("success", mensagem)]
    assert turno.falado == [mensagem]
    evento = motor.eventos[-1][1]  # type: ignore[attr-defined]
    assert evento["event"] == "added"
    assert evento["id"] == "1"


# ------------------------------------------------------ automacoes apagar ---


def test_apagar_automacao_so_aceita_id_do_chat(tmp_path):
    from aya.control.center import ControlCenter

    centro = ControlCenter.__new__(ControlCenter)
    centro.store = MemoryStore(tmp_path / "aya.db")
    try:
        with pytest.raises(ValueError, match="codigo"):
            centro.delete_automation("memory:daily")
        with pytest.raises(KeyError):
            centro.delete_automation("user:nao-existe")
        centro.store.upsert_automation(
            id="user:estudar",
            skill="reminder",
            days="0,2,4",
            at="09:00",
            name="estudar",
        )
        assert centro.delete_automation("user:estudar")["deleted"] is True
        assert centro.store.get_automation("user:estudar") is None
    finally:
        centro.store.close()


def test_rota_apagar_automacao(tmp_path):
    from aya.interface.remote import RemoteUI
    from aya.serve.server import ServeServer
    from tests.http_de_teste import pedir

    class Alvo:
        def health(self):
            return {"model": "fake"}

        def sessions(self):
            return []

        def models(self):
            return []

        def switch_model(self, slug):
            return []

        def search(self, query, limit=8):
            return []

        def turn(self, text):
            return "r1"

        def decide(self, request_id, decision):
            return None

        def abort(self):
            return None

        class Centro:
            def delete_automation(self, automation_id: str):
                if automation_id.startswith("user:"):
                    return {"deleted": True, "id": automation_id}
                raise ValueError("automacao do codigo: pause no painel")

        centro = Centro()

    servidor = ServeServer(Alvo(), RemoteUI(), host="127.0.0.1", port=0)  # type: ignore[arg-type]
    base = servidor.start()
    try:
        resposta = pedir(base, "POST", "/automations/delete", {"id": "user:x"})
        assert resposta.status == 503  # sem Control Center no alvo falso
        assert resposta.corpo["error"] == "no_center"
    finally:
        servidor.shutdown()


