"""Cliente HTTP e servidor de teste: um so para toda a familia `serve_*`.

Cada `tests/test_serve_*.py` tinha a sua copia de `_pedir` (4 copias, ~90
linhas) e cada uma devolvia uma coisa diferente: `(status, corpo)`,
`(status, corpo, set_cookie)` ou aceitando bytes. Isso fazia o mesmo defeito
aparecer em um arquivo e nao em outro — e foi assim que as 10 rotas
`/backlog` sumiram sem nada ficar vermelho.

Aqui a assinatura e' uma: `pedir(...) -> Resposta`, com os campos que os testes
usam (`status`, `corpo`, `bruto`, `set_cookie`). Quem precisa de bytes passa
`corpo=bytes`; quem precisa de outro `Content-Type` passa `tipo=`.
"""

from __future__ import annotations

import http.client
import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Resposta:
    """O que um teste de transporte precisa ver, e nada alem disso."""

    status: int
    bruto: bytes
    set_cookie: str = ""

    @property
    def corpo(self) -> Any:
        """JSON decodificado; o texto cru quando nao e' JSON."""
        try:
            return json.loads(self.bruto)
        except ValueError:
            return self.bruto


def pedir(
    base: str,
    metodo: str,
    caminho: str,
    corpo: Any = None,
    *,
    tipo: str = "application/json",
    token: str = "",
    cookie: str = "",
    timeout: int = 10,
) -> Resposta:
    """Faz um pedido HTTP para o servidor de teste em `base`.

    `corpo` aceita `dict`/`list` (vira JSON), `bytes` (vai cru) ou `None`.
    """
    host, porta = base.removeprefix("http://").split(":")
    conexao = http.client.HTTPConnection(host, int(porta), timeout=timeout)
    cabecalhos: dict[str, str] = {}
    if token:
        cabecalhos["Authorization"] = f"Bearer {token}"
    if cookie:
        cabecalhos["Cookie"] = cookie

    dados: bytes | None
    if corpo is None:
        dados = None
    elif isinstance(corpo, bytes):
        dados = corpo
    else:
        dados = json.dumps(corpo).encode()
    if dados is not None:
        cabecalhos["Content-Type"] = tipo

    try:
        conexao.request(metodo, caminho, body=dados, headers=cabecalhos)
        resposta = conexao.getresponse()
        bruto = resposta.read()
        return Resposta(
            status=resposta.status,
            bruto=bruto,
            set_cookie=resposta.getheader("Set-Cookie") or "",
        )
    finally:
        conexao.close()


def cookie_de(set_cookie: str) -> str:
    """`"aya_chat=abc; Path=/; ..."` -> `"aya_chat=abc"` (o que o cliente manda)."""
    return set_cookie.split(";", 1)[0].strip()


__all__ = ["Resposta", "cookie_de", "pedir"]
