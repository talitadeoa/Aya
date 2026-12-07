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
    class Antigo:
        pass

    resultado = anotar_pendencia({"texto": "algo"}, _ctx(tmp_path, Antigo()))
    assert resultado.ok is False
    assert "perfil" in resultado.content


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
    assert parametros["properties"]["acao"]["enum"] == [
        "add",
        "done",
        "remove",
        "project_add",
        "project_remove",
    ]
    assert parametros["required"] == ["acao"]
