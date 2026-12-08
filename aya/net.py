"""HTTP/JSON e credenciais: o mecanismo que os clientes de dominio repetem.

Aqui mora so o que todo cliente de servico externo refaz: ler o `.env`,
resolver credencial (arquivo primeiro, ambiente depois), juntar `base_url`,
mandar cabecalho, tratar erro de transporte e de status e decodificar JSON.

O dominio **nao** mora aqui: nomes de tabela, parametros, URL da API, o formato
dos dados e as mensagens de negocio ficam no perfil, que usa este modulo como
servico generico do motor. Nada aqui importa `aya_personal`: a seta e' unica.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import httpx

from aya.config import parse_dotenv

__all__ = ["EnvSource", "HttpJsonError", "JsonClient", "load_env_file"]


def load_env_file(path: str | Path) -> dict[str, str]:
    """Le um `.env` com o parser do nucleo (`aya.config.parse_dotenv`).

    Uma regra so para todo mundo: comentario no fim da linha nao entra no
    valor. Arquivo ausente ou ilegivel devolve `{}` - credencial faltando e'
    estado normal (o cliente fica desabilitado), nao erro de boot.
    """
    try:
        texto = Path(path).expanduser().read_text(encoding="utf-8")
    except OSError:
        return {}
    return parse_dotenv(texto)


class EnvSource:
    """Credenciais de um servico: os `.env` em ordem e depois `os.environ`.

    Mesma semantica que cada cliente tinha por si: por nome, o primeiro valor
    **nao vazio** vence; valor vazio no arquivo cai para o proximo arquivo e
    depois para o ambiente.
    """

    def __init__(self, *arquivos: str | Path):
        self.arquivos = tuple(load_env_file(arquivo) for arquivo in arquivos)

    def get(self, *nomes: str) -> str:
        for nome in nomes:
            for dados in self.arquivos:
                valor = dados.get(nome, "")
                if valor:
                    return valor
            valor = os.environ.get(nome, "")
            if valor:
                return valor
        return ""


class HttpJsonError(RuntimeError):
    """Erro padrao de transporte/status; o dominio troca pela propria classe.

    `status` e' o codigo HTTP quando a falha veio do status e `None` quando foi
    de transporte; `detalhe` e' o texto extraido do corpo (ou `""`). A classe
    de dominio passada em `JsonClient(erro=...)` tambem ganha os dois atributos
    (setados na instancia), para quem precisa distinguir os casos - e montar a
    propria mensagem - sem parsear a mensagem do motor.
    """

    status: int | None = None
    detalhe: str = ""


class JsonClient:
    """Cliente JSON assincrono sobre `httpx`.

    `headers` pode ser dict ou callable sem argumentos (o callable e' chamado a
    cada requisicao: cabecalho pode depender de token). `erro` e' a classe
    levantada em falha; o dominio passa a dele (`AgendaError`, `XError`) para
    quem chama continuar capturando o que ja capturava. `http` injeta um
    `httpx.AsyncClient` (testes); sem ele, o cliente cria o proprio - e nesse
    caso, e so nesse, `aclose()` fecha.
    """

    def __init__(
        self,
        base_url: str = "",
        *,
        headers: Mapping[str, str] | Callable[[], Mapping[str, str]] | None = None,
        timeout: float = 15.0,
        erro: type[RuntimeError] = HttpJsonError,
        http: httpx.AsyncClient | None = None,
    ):
        self.base_url = (base_url or "").rstrip("/")
        self.headers = headers
        self.timeout = timeout
        self.erro = erro
        self._http = http
        self._dono = http is None

    # ------------------------------------------------------------- transporte
    def _cliente(self) -> httpx.AsyncClient:
        # Criado sob demanda e pelo modulo `httpx`: um teste que troca
        # `httpx.AsyncClient` depois do import continua valendo aqui.
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self.timeout)
        return self._http

    def _url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        if not self.base_url:
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def _cabecalhos(self, headers: Mapping[str, str] | None) -> dict[str, str]:
        base = self.headers() if callable(self.headers) else (self.headers or {})
        enviados = dict(base)
        if headers:
            enviados.update(headers)
        return enviados

    def _detalhe(self, resposta: httpx.Response) -> str:
        try:
            dados = resposta.json()
        except ValueError:
            return resposta.text[:200]
        if isinstance(dados, dict):
            for chave in ("detail", "title", "error"):
                valor = dados.get(chave)
                if valor:
                    return str(valor)
        return resposta.text[:200]

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        data: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any] | list[Any]:
        url = self._url(path)
        host = httpx.URL(url).host or url
        try:
            resposta = await self._cliente().request(
                method,
                url,
                params=params,
                json=json,
                data=data,
                headers=self._cabecalhos(headers),
            )
        except httpx.HTTPError as exc:
            raise self._falha(f"falha ao conectar em {host}: {exc}") from exc
        if not resposta.is_success:
            detalhe = self._detalhe(resposta)
            raise self._falha(
                f"{host} respondeu {resposta.status_code}: {detalhe}",
                status=resposta.status_code,
                detalhe=detalhe,
            )
        if not resposta.content:
            return {}
        return resposta.json()

    def _falha(
        self, mensagem: str, *, status: int | None = None, detalhe: str = ""
    ) -> RuntimeError:
        erro = self.erro(mensagem)
        erro.status = status  # type: ignore[attr-defined]
        erro.detalhe = detalhe  # type: ignore[attr-defined]
        return erro

    async def __aenter__(self) -> JsonClient:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.aclose()

    async def get(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any] | list[Any]:
        return await self.request("GET", path, params=params, headers=headers)

    async def aclose(self) -> None:
        """Fecha o `httpx` so quando este objeto o criou."""
        if self._dono and self._http is not None:
            await self._http.aclose()
            self._http = None
