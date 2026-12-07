"""Paginas web servidas pelo proprio `aya serve`.

Sem framework e sem bundler de proposito: o navegador e so mais uma tela do
mesmo motor. Duas paginas:

* ``/`` — o chat (`static/index.html`), contrato dos eventos descrito em
  ``aya/interface/remote.py``.
* ``/control`` — o Agent Control Center (`static/control.html`), que fala com
  ``/control/api/*`` e exige ``AYA_CONTROL_TOKEN``.

O chat autentica por sessao (cookie ``aya_chat``, trocado em ``POST /session``)
ou pelo cabecalho ``Authorization``; por isso o SSE e lido com ``fetch`` +
``ReadableStream`` em vez de ``EventSource`` (que nao permite cabecalho proprio)
e o JS compartilhado vive em ``/static/shared.js``. Token na URL vazaria em log
e historico.
"""

from __future__ import annotations

from pathlib import Path

STATIC_DIR = Path(__file__).with_name("static")
PAGE_PATH = STATIC_DIR / "index.html"
ICON_PATH = STATIC_DIR / "icon.png"
ICON_SVG_PATH = STATIC_DIR / "icon.svg"

# Arquivos servidos ao chat. Allowlist explicita: nada de resolver caminho vindo
# da URL (``..`` nunca chega ao disco) e nada de expor o ``instances.json``.
# O icone tem duas versoes do MESMO desenho: ``icon.svg`` (fonte, nitida em
# qualquer tamanho) e ``icon.png`` (fallback para navegador sem SVG e para o
# ``/favicon.ico``).
STATIC_ASSETS = (
    "shared.js",
    # Tela de pendencias: do NUCLEO (projetos e tarefas todo mundo tem). O
    # `index.html` a importa em `carregarPendencias`; sem perfil, e' ela que
    # desenha o card do aside e a view `#pendencias`.
    "pendencias.js",
    "themes.css",
    "ui.css",
    "icon.png",
    "icon.svg",
    "star.png",
)
# Arquivos do painel que podem ser servidos.
CONTROL_ASSETS = (
    "control.html",
    "control.css",
    "control.js",
    "shared.js",
    "themes.css",
    "ui.css",
    "icon.png",
    "icon.svg",
    "star.png",
)
_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def page() -> bytes:
    """HTML da pagina do chat.

    Lido do disco a cada requisicao de proposito: a tela muda enquanto o motor
    roda, e um `lru_cache` aqui fazia o `/` continuar servindo o HTML antigo
    (e uma pagina nova nao entra ate reiniciar o `serve`) — o arquivo tem ~100
    KB e so e lido quando alguem carrega a pagina, nao no caminho do turno.
    O mesmo vale para os assets (`_asset` ja le sempre).
    """
    return PAGE_PATH.read_bytes()


def content_type() -> str:
    return "text/html; charset=utf-8"


def icon() -> tuple[bytes, str]:
    """Icone da Aya em PNG (o mesmo nas duas telas, e o ``/favicon.ico``)."""
    return ICON_PATH.read_bytes(), _CONTENT_TYPES[".png"]


def icon_svg() -> tuple[bytes, str]:
    """Icone vetorial — a fonte do PNG, servido para quem entende SVG."""
    return ICON_SVG_PATH.read_bytes(), _CONTENT_TYPES[".svg"]


def control_page() -> bytes:
    """HTML do Control Center (publico; a API e que exige token)."""
    return (STATIC_DIR / "control.html").read_bytes()


def _asset(nome: str, permitidos: tuple[str, ...]) -> tuple[bytes, str] | None:
    if nome not in permitidos:
        return None
    caminho = STATIC_DIR / nome
    if not caminho.is_file():
        return None
    tipo = _CONTENT_TYPES.get(caminho.suffix, "application/octet-stream")
    return caminho.read_bytes(), tipo


def static_asset(name: str) -> tuple[bytes, str] | None:
    """Asset compartilhado do chat por nome, ou None se nao estiver na allowlist."""
    return _asset(name, STATIC_ASSETS)


def control_asset(name: str) -> tuple[bytes, str] | None:
    """Asset do painel por nome, ou None se nao estiver na allowlist."""
    return _asset(name, CONTROL_ASSETS)


def profile_asset(name: str) -> tuple[bytes, str] | None:
    """Arquivo de tela declarado pelo perfil (``Capability.views``).

    Só o que o proprio perfil declarou em ``views`` e servido: a allowlist vem
    do registro, nunca da URL. O arquivo mora em ``views["dir"]`` (o pacote do
    perfil); sem esse diretorio, o nucleo procura em ``static/`` (compativel
    com quem ja publicava um asset proprio).

    Um modulo importado pelo navegador pode pedir outro arquivo do mesmo
    diretorio (``./x.js``); por isso a checagem e: o arquivo existe **dentro**
    do diretorio declarado e o caminho resolvido nao escapa dele.
    """
    from aya import capabilities

    views = capabilities.views()
    permitidos = {
        str(item.get("script") or "")
        for item in (views.get("views") or [])
        if isinstance(item, dict)
    }
    if not name or name not in permitidos:
        return None
    raiz = Path(str(views.get("dir") or "")).expanduser()
    if not raiz.is_dir():
        raiz = STATIC_DIR
    raiz = raiz.resolve()
    caminho = (raiz / name).resolve()
    if raiz not in caminho.parents or not caminho.is_file():
        return None
    tipo = _CONTENT_TYPES.get(caminho.suffix, "application/octet-stream")
    return caminho.read_bytes(), tipo


def views() -> list[dict[str, str]]:
    """Telas do perfil publicadas para o web (``GET /views``)."""
    from aya import capabilities

    itens: list[dict[str, str]] = []
    for item in capabilities.views().get("views") or []:
        if not isinstance(item, dict):
            continue
        ident = str(item.get("id") or "").strip()
        rota = str(item.get("hash") or "").strip()
        if not ident or not rota:
            continue
        itens.append(
            {
                "id": ident,
                "hash": rota,
                "title": str(item.get("title") or ident),
                "script": str(item.get("script") or ""),
            }
        )
    return itens
