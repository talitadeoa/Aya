"""Ferramenta ``anotar_pendencia``: o mecanismo do nucleo, o corpo do perfil.

O nucleo nao tem colecao de pendencias (agenda/backlog/tarefas sao dominio de
perfil). O que se testa aqui e' o **mecanismo**:

* sem `Capability.pending_label`, a ferramenta nao existe (repo generico);
* com label, ela entra no ToolSet e chama `pending_create` do motor;
* o erro de regra vira resposta para o modelo, nao excecao;
* motor sem o metodo falha explicito em vez de silencio.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from aya import capabilities
from aya.agent.tools import build_tools
from aya.agent.tools.base import ToolContext
from aya.agent.tools.pendencias import anotar_pendencia, build_pending_tools


class Motor:
    """`Orchestrator` minimo: so' o metodo que a ferramenta chama."""

    def __init__(self, erro: Exception | None = None) -> None:
        self.chamadas: list[tuple[str, str]] = []
        self.erro = erro

    def pending_create(self, texto: str, projeto: str = "") -> dict[str, Any]:
        self.chamadas.append((texto, projeto))
        if self.erro is not None:
            raise self.erro
        return {"id": 7, "title": texto, "project": projeto or "chat"}


def _ctx(tmp_path: Path, motor: Any) -> ToolContext:
    ctx = ToolContext(tmp_path)
    ctx.orchestrator = motor
    return ctx


@pytest.fixture()
def com_colecao():
    """Registra a capacidade que declara a colecao e desfaz no fim."""
    capabilities.register(
        capabilities.Capability(id="teste-pendencias", pending_label="tarefas")
    )
    try:
        yield "tarefas"
    finally:
        capabilities.unregister("teste-pendencias")


def test_sem_perfil_a_ferramenta_nao_existe(tmp_path):
    """O repo publico continua generico: nenhuma colecao, nenhuma ferramenta."""
    assert capabilities.pending_label() == ""
    nomes = build_tools(ToolContext(tmp_path)).names()
    assert "anotar_pendencia" not in nomes
    assert build_pending_tools("") == []


def test_com_colecao_a_ferramenta_entra(tmp_path, com_colecao):
    nomes = build_tools(ToolContext(tmp_path)).names()
    assert "anotar_pendencia" in nomes


def test_rotulo_do_perfil_vira_a_descricao(tmp_path, com_colecao):
    """O nome que a pessoa le e' do perfil ("tarefas"), nao do nucleo."""
    ferramenta = build_tools(ToolContext(tmp_path)).get("anotar_pendencia")
    assert ferramenta is not None
    assert "tarefas" in ferramenta.description
    assert "pendencia" not in ferramenta.description


def test_anota_e_devolve_o_resumo(tmp_path):
    motor = Motor()
    resultado = anotar_pendencia(
        {"texto": "revisar o PR", "projeto": "aya"}, _ctx(tmp_path, motor)
    )
    assert resultado.ok
    assert motor.chamadas == [("revisar o PR", "aya")]
    assert "id=7" in resultado.content
    assert "revisar o PR" in resultado.content


def test_texto_vazio_nao_chama_o_motor(tmp_path):
    motor = Motor()
    resultado = anotar_pendencia({"texto": "   "}, _ctx(tmp_path, motor))
    assert resultado.ok is False
    assert motor.chamadas == []


def test_erro_de_regra_vira_resposta_para_o_modelo(tmp_path):
    """Projeto desconhecido nao e' excecao: o modelo precisa ler o motivo."""
    motor = Motor(erro=ValueError("projeto desconhecido: xpto (existem: aya)"))
    resultado = anotar_pendencia({"texto": "algo", "projeto": "xpto"}, _ctx(tmp_path, motor))
    assert resultado.ok is False
    assert "xpto" in resultado.content


def test_motor_sem_metodo_falha_explicito(tmp_path):
    """Sem o servico, a resposta diz o que houve -- e **nao** fala de permissao.

    A mensagem antiga ("falta o perfil que declara a colecao") era lida pelo
    modelo como bloqueio de permissao e repassada assim para a pessoa, que
    concluia que a Aya nao podia mexer nas proprias pendencias.
    """
    class Antigo:
        pass

    resultado = anotar_pendencia({"texto": "algo"}, _ctx(tmp_path, Antigo()))
    assert resultado.ok is False
    assert "servico de pendencias" in resultado.content
    assert "Nao e' permissao" in resultado.content


def test_ferramenta_nao_pede_aprovacao():
    """Anotar e' registro de intencao; executar o item e' que pede permissao."""
    ferramentas = build_pending_tools("pendências")
    assert ferramentas
    assert ferramentas[0].requires_approval is False


# ------------------------------------------------ a ferramenta multi-acao ---


class MotorComAcoes:
    """`Orchestrator` minimo com o contrato novo (`pending_edit`)."""

    def __init__(self, erro: Exception | None = None) -> None:
        self.chamadas: list[tuple[str, dict[str, Any]]] = []
        self.erro = erro

    def pending_edit(self, acao: str, **campos: Any) -> dict[str, Any]:
        self.chamadas.append((acao, campos))
        if self.erro is not None:
            raise self.erro
        if acao == "remove":
            return {"ok": True, "action": "remove", "id": campos["id"], "message": "removida"}
        if acao == "project_remove":
            return {
                "ok": True,
                "action": "project_remove",
                "project": campos["projeto"],
                "result": {"items": 3},
                "message": "projeto apagado",
            }
        return {
            "ok": True,
            "action": acao,
            "item": {"id": 7, "title": campos.get("texto", ""), "project": "aya"},
            "message": "feito",
        }


def test_a_acao_vira_o_primeiro_campo_do_pedido(tmp_path):
    motor = MotorComAcoes()
    resultado = anotar_pendencia(
        {"acao": "done", "id": "12"}, _ctx(tmp_path, motor)
    )
    assert resultado.ok
    assert motor.chamadas == [("done", {"id": "12"})]


def test_apagar_item_resume_uma_linha(tmp_path):
    motor = MotorComAcoes()
    resultado = anotar_pendencia({"acao": "remove", "id": 12}, _ctx(tmp_path, motor))
    assert resultado.ok
    assert "removida" in resultado.content
    assert "id=12" in resultado.content


def test_apagar_projeto_diz_quantos_itens_sairam(tmp_path):
    motor = MotorComAcoes()
    resultado = anotar_pendencia(
        {"acao": "project_remove", "projeto": "blog"}, _ctx(tmp_path, motor)
    )
    assert resultado.ok
    assert "projeto apagado" in resultado.content
    assert "3 item(ns)" in resultado.content


def test_erro_do_motor_nao_levanta(tmp_path):
    """Id que nao existe e' resposta para o modelo, nunca excecao no turno."""
    motor = MotorComAcoes(erro=ValueError("item #99 nao existe"))
    resultado = anotar_pendencia({"acao": "remove", "id": 99}, _ctx(tmp_path, motor))
    assert resultado.ok is False
    assert "99" in resultado.content


def test_motor_antigo_so_anota(tmp_path):
    """Nucleo velho + perfil novo: `add` continua valendo, o resto recusa."""
    motor = Motor()
    assert anotar_pendencia({"acao": "add", "texto": "algo"}, _ctx(tmp_path, motor)).ok
    resultado = anotar_pendencia({"acao": "remove", "id": 1}, _ctx(tmp_path, motor))
    assert resultado.ok is False
    assert "so sabe anotar" in resultado.content


def test_o_schema_declara_a_acao_obrigatoria():
    ferramenta = build_pending_tools("pendências")[0]
    parametros = ferramenta.parameters
    # O enum tem de cobrir o que `pending_edit` aceita: quando o schema ficou
    # menor que o servico, o modelo nao via `edit`/`move` e caia em bash/write
    # (que pedem aprovacao) para mexer no `.md` a mao.
    assert parametros["properties"]["acao"]["enum"] == [
        "add",
        "done",
        "remove",
        "edit",
        "move",
        "project_add",
        "project_edit",
        "project_remove",
    ]
    assert parametros["required"] == ["acao"]


# ------------------------------------- o servico do motor (v14) ---


@pytest.fixture()
def motor_com_servico(tmp_path: Path):
    """Motor no formato de producao: o corpo mora em `motor.pendencias`."""
    from aya.config import Config as _Config
    from aya.controller.pendencias import PendenciasService
    from aya.memory.store import MemoryStore

    cfg = _Config.load(
        config_path=tmp_path / "config.toml",
        env={"AYA_DATA_DIR": str(tmp_path / "data")},
    )
    cfg.extras = {
        **(cfg.extras or {}),
        "pendencias": {"enabled": True, "fontes": [str(tmp_path / "pendencias")]},
    }
    store = MemoryStore(tmp_path / "aya.db")
    servico = PendenciasService(cfg, store, directory=tmp_path)
    eventos: list[tuple[str, dict[str, Any]]] = []
    servico.set_watch(lambda tipo, dados: eventos.append((tipo, dict(dados))))

    class Motor:
        pendencias = servico

    class Ctx:
        orchestrator = Motor()

    yield Ctx(), servico, eventos
    store.close()


def test_o_servico_do_motor_e_quem_edita(motor_com_servico):
    """`pending_edit` mora no servico, nao no `Orchestrator` (regressao).

    Antes a ferramenta olhava so' `ctx.orchestrator` e respondia "este motor nao
    sabe editar pendencias": nada mudava na tela quando o MODELO (e nao o
    atalho de conversa) criava o item.
    """
    ctx, servico, eventos = motor_com_servico
    resultado = anotar_pendencia({"acao": "add", "texto": "comprar cafe"}, ctx)
    assert resultado.ok, resultado.content
    assert [item["title"] for item in servico.list_items()] == ["comprar cafe"]
    assert eventos and eventos[0][0] == "backlog"
    assert eventos[0][1]["event"] == "added"


def test_o_aviso_de_tela_sai_antes_da_resposta(motor_com_servico):
    """O card ja' mudou quando a ferramenta devolve: sem esperar o fim do turno.

    A escrita avisa de forma sincrona (nada de thread nem de loop): quando o
    modelo recebe o resultado, o evento `backlog` ja' esta' na fila do SSE.
    """
    ctx, _servico, eventos = motor_com_servico
    assert eventos == []
    anotar_pendencia({"acao": "add", "texto": "x"}, ctx)
    assert [dado.get("event") for _, dado in eventos] == ["added"]


def test_projeto_novo_aparece_no_card_sem_item(motor_com_servico):
    """Criar projeto pelo chat redesenha o card E o grupo aparece na lista."""
    ctx, servico, _eventos = motor_com_servico
    anotar_pendencia({"acao": "project_add", "projeto": "site"}, ctx)
    grupos = {g["project"]: g for g in servico.snapshot()["groups"]}
    assert "site" in grupos
    assert grupos["site"]["items"] == []
    assert grupos["site"]["open"] is False
    # O cabecalho nao pode dizer "falta configurar" nem inventar executor.
    assert grupos["site"]["executor"] in {"manual", "pr", "pasta"}
    assert grupos["site"]["needs_setup"] is (
        grupos["site"]["needs_repo"] or grupos["site"]["needs_pasta"]
    )
