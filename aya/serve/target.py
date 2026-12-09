"""O que o transporte precisa saber do motor: o `Target` e a ponte de loop.

O `Target` e o protocolo minimo (o que todo alvo responde). O resto do que uma
rota usa e **opcional**: rota que precisa de um metodo ausente responde 503 em
vez de estourar `AttributeError` (`Ctx.alvo`/`Ctx.opcional` em `serve/rotas`).

`CAPACIDADES` e' a fonte unica dos repasses: nome do metodo no `Target` ->
atributo do `Orchestrator` que ele delega. O `OrchestratorTarget` (app.py) gera
a delegacao por `__getattr__` a partir daqui; sem isso, cada metodo do motor
viraria uma linha de repasse a mao (F3). `Assinatura` existe para o teste
provar forma (aridade) e nao so' presenca.

`_aguardar` resolve um awaitable no loop do motor: o socket vive na thread do
`ThreadingHTTPServer`, o awaitable no loop do `Orchestrator`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Assinatura:
    """Um metodo do `Target` que delega a um atributo do motor.

    `atributo` e' o caminho no `Orchestrator` (com pontos para servico,
    `pendencias.snapshot`). `assincrono` marca o que devolve awaitable: a
    delegacao nao muda (devolve o awaitable como esta; `Ctx.aguardar` resolve
    no loop), mas o teste e a tabela dizem a forma.
    """

    atributo: str
    assincrono: bool = False


#: A unica fonte dos repasses do `Target` (F3). Metodo com logica — turno, a
#: ponte de loop (`models`/`switch_model`/`speak`/`run_awaitable`), voz, eco e
#: `_pendencias` — fica no `app.py`: repasse puro e' o que so' chama o motor.
CAPACIDADES: dict[str, Assinatura] = {
    # --- pendencias: tudo e' o servico `self.pendencias` do motor ---
    "pendencias_snapshot": Assinatura("pendencias.snapshot"),
    "pendencias_add": Assinatura("pendencias.add"),
    "pendencias_edit": Assinatura("pendencias.pending_edit"),
    "pendencias_remove_project": Assinatura("pendencias.remover_projeto"),
    "pendencias_set_project": Assinatura("pendencias.salvar_projeto"),
    "pendencias_set_item": Assinatura("pendencias.set_item"),
    "pendencias_concluir": Assinatura("pendencias.concluir"),
    "pendencias_remove": Assinatura("pendencias.remove"),
    "pendencias_enqueue": Assinatura("pendencias.run"),
    "pendencias_sync": Assinatura("pendencias.sync_async", assincrono=True),
    "pendencias_set_repo": Assinatura("pendencias.set_repo"),
}


def resolver(orc: Any, caminho: str) -> Any:
    """Atributo do motor pelo caminho com pontos (`pendencias.snapshot`).

    Devolve `None` (motor sem o servico) sem levantar: a rota traduz em 503
    pelo `Ctx.alvo`, e o teste de forma nao depende de um motor completo.
    """
    atual: Any = orc
    for parte in caminho.split("."):
        atual = getattr(atual, parte, None)
        if atual is None:
            return None
    return atual


class Target(Protocol):
    """O que o transporte precisa saber do motor. `aya/serve/app.py` liga nisso."""

    def health(self) -> dict[str, Any]: ...

    def sessions(self) -> list[dict[str, Any]]: ...

    def models(self) -> list[dict[str, Any]]:
        """Modelos disponiveis (lista vazia = nenhum provedor com chave)."""

    def switch_model(self, slug: str) -> list[str]:
        """Troca o modelo e devolve as mensagens do /modelo."""

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Busca no Second Brain. Lista vazia = nada encontrado."""

    def turn(self, text: str) -> str:
        """Agenda um turno e devolve o id do run (nao espera terminar)."""

    def decide(self, request_id: str, decision: str) -> None: ...

    def abort(self) -> None: ...


def _opcional(target: Any, nome: str) -> Any:
    """Metodo opcional do `Target` (rota que so existe em motor de verdade).

    Os fakes dos testes implementam so o basico: sem o metodo a rota responde
    503 ("nao disponivel neste motor") em vez de estourar AttributeError.
    """
    funcao = getattr(target, nome, None)
    return funcao if callable(funcao) else None


def _aguardar(handler: Any, resultado: Any) -> Any:
    """Espera um awaitable rodando no loop do motor, sem bloquear o HTTP.

    Mesmo padrao do ``control_api._aguardar``: o socket vive na thread do
    servidor, o awaitable tem de rodar no loop do ``Orchestrator``.
    """
    if not hasattr(resultado, "__await__"):
        return resultado
    esperar = getattr(handler.app.target, "run_awaitable", None)
    if esperar is None:
        raise RuntimeError("motor sem runner para operacoes assincronas")
    return esperar(resultado)


__all__ = ["Target", "_aguardar", "_opcional"]
