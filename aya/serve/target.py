"""O que o transporte precisa saber do motor: o `Target` e a ponte de loop.

O `Target` e o protocolo minimo (o que todo alvo responde). O resto do que uma
rota usa e **opcional**: rota que precisa de um metodo ausente responde 503 em
vez de estourar `AttributeError` (`Ctx.alvo`/`Ctx.opcional` em `serve/rotas`).

`_aguardar` resolve um awaitable no loop do motor: o socket vive na thread do
`ThreadingHTTPServer`, o awaitable no loop do `Orchestrator`.
"""

from __future__ import annotations

from typing import Any, Protocol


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
