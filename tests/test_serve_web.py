"""O web do `aya serve`: paleta de comandos, sessoes e eco de idiomas.

Tres contratos que a tela depende e que quebram em silencio:

* o ``index.html`` nao pode ter ``id`` repetido nem ``$("#x")`` apontando para
  elemento que nao existe (isso foi o bug do botao "sessoes", que pegava o
  ``<dialog>`` e chamava ``showModal`` num ``<button>``);
* ``GET /commands`` serve o mesmo catalogo da ajuda do terminal;
* ``POST /chinese`` liga o eco no motor (qualquer idioma) e o evento ``zh`` so
  e emitido com ele ligado; ``GET /languages``/``POST /language`` sao o dialog
  "idiomas", que oferece 中文, English e Français e manda o idioma escolhido
  no `lang` do evento (o `zh` fixo do passado nao existe mais).
"""

from __future__ import annotations

import asyncio
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

from aya.controller import command_catalog
from aya.interface.remote import RemoteUI
from aya.serve.app import OrchestratorTarget
from aya.serve.server import ServeServer
from tests.http_de_teste import pedir

RAIZ = Path(__file__).resolve().parent.parent
INDEX = RAIZ / "aya" / "serve" / "static" / "index.html"


# ------------------------------------------------------------------ html ---


class _Ids(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.soma: list[int] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for nome, valor in attrs:
            if nome == "id" and valor:
                self.ids.append(valor)


def _html() -> tuple[str, _Ids]:
    texto = INDEX.read_text(encoding="utf-8")
    coletor = _Ids()
    coletor.feed(texto)
    return texto, coletor


def test_nenhum_id_repetido_no_index():
    """`#sessoes` era o botao *e* o dialog: `$("#sessoes")` devolvia o botao."""
    _, coletor = _html()
    repetidos = {item for item in coletor.ids if coletor.ids.count(item) > 1}
    assert repetidos == set()


def test_todo_seletor_de_id_existe_no_html():
    texto, coletor = _html()
    usados = set(re.findall(r'\$\("#([a-z0-9-]+)"\)', texto))
    faltando = usados - set(coletor.ids)
    assert faltando == set(), f"$() aponta para id inexistente: {faltando}"


def test_botao_de_voz_no_html():
    """O modo voz e um contrato entre HTML, JS e rotas `/voice/*`.

    O botao mora no composer (o canto direito, onde antes ficava `enviar`) e o
    icone e a estrelinha (`/static/star.png`) — nao o emoji de microfone.
    """
    texto, _ = _html()
    assert 'id="btn-voz"' in texto and 'hidden' in texto.split('id="btn-voz"')[1][:200]
    # Dentro do `.composer`: no desktop só a voz (o Enter envia); o botao
    # `enviar` e do toque e o CSS so o mostra em tela pequena/`pointer: coarse`.
    composer = texto.split('class="composer"')[1].split("</div>")[0]
    assert 'id="btn-voz"' in composer and 'id="enviar"' in composer
    assert composer.index('id="enviar"') < composer.index('id="btn-voz"')
    assert "#enviar { display: none; }" in texto
    assert "@media (max-width: 820px), (pointer: coarse) { #enviar { display: inline-block; } }" in texto
    assert '$("#enviar").addEventListener("click", enviar)' in texto
    # Estrelinha em PNG, sem emoji de microfone.
    assert '/static/star.png' in texto
    assert "🎙" not in texto
    # O botao so aparece depois de `GET /voice`; o Enter passa por `vozEnter`.
    assert 'carregarVoz()' in texto
    assert 'vozEnter()' in texto
    assert '/voice/listen' in texto and '/voice/speak' in texto and '/voice/stop' in texto
    # Ao terminar o turno falado, a resposta e falada e o mic volta.
    assert 'vozFalar(' in texto and 'vozSilenciar(' in texto
    # `M` e o atalho de mudo (como na TUI), nao o Enter.
    assert 'vozAlternarMudo()' in texto and 'teclaMudo(' in texto
    assert '"m"' in texto and '"M"' in texto
    # O estado "transcrevendo" aparece de verdade: a tela sonda `GET /voice`,
    # que publica a fase da escuta — antes ela so existia no rotulo.
    assert 'vozSondar(' in texto and 'dados.state === "transcrevendo"' in texto
    assert 'state' in texto


def test_enter_solta_a_gravacao_do_navegador():
    """No modo navegador o Enter fecha a gravacao local, sem abortar o upload."""
    texto, _ = _html()
    trecho = texto.split("function vozEnter()", 1)[1].split("function ", 1)[0]
    assert 'voz.fonte === "browser"' in trecho
    assert "voz.pararGravacao()" in trecho
    assert 'vozEstado("transcrevendo")' in trecho


def test_enter_do_modo_voz_nao_silencia():
    """Enter envia; quem cala o microfone e o `M` (bug: Enter ficava mudo)."""
    texto, _ = _html()
    trecho = texto.split("function vozEnter()", 1)[1].split("function ", 1)[0]
    # No estado silenciado o Enter so avisa do atalho, nunca religa nem cala.
    assert "vozAlternarMudo(" not in trecho
    assert 'aviso(' in trecho and "M" in trecho
    # O unico caminho que pausa o microfone e o atalho/erro, nao o Enter.
    assert "voz.manual = true" in trecho


# --------------------------------------------------------------- temas ---

# Os temas do web vem do app Agenda (`app/styles/themes.css` la), traduzidos
# para as 11 variaveis do chat. O contrato que quebra em silencio:
#
# * o `themes.css` e servido pelas DUAS telas e traz um bloco por tema;
# * todas as variaveis que o chat/painel consomem existem em cada bloco (um
#   `[data-theme]` incompleto fica com cor de outro tema no meio da tela);
# * nenhum `.css`/`.html` define cor solta fora dos temas (senao o tema nao
#   pega aquele pixel).
VARS = (
    "--bg",
    "--panel",
    "--panel2",
    "--line",
    "--fg",
    "--dim",
    "--accent",
    "--accent-txt",
    "--warn",
    "--err",
    "--user",
    "--sobre-accent",
)
TEMAS = (
    "catppuccin-light",
    "golden-hour",
    "dracula-light",
    "catppuccin",
    "obsidian-forge",
    "dracula-night",
    "midnight",
)


def _temas_css() -> str:
    return (RAIZ / "aya" / "serve" / "static" / "themes.css").read_text(encoding="utf-8")


def _bloco(css: str, seletor: str) -> str:
    """Corpo do primeiro bloco `seletor { ... }` do CSS (sem as chaves)."""
    achado = re.search(re.escape(seletor) + r"\s*\{([^}]*)\}", css)
    assert achado is not None, f"bloco {seletor} ausente"
    return achado.group(1)


def test_cada_tema_tem_todas_as_cores():
    """Bloco incompleto nao acusa no navegador: mistura as cores de dois temas."""
    css = _temas_css()
    for tema in TEMAS:
        corpo = _bloco(css, f'[data-theme="{tema}"]')
        faltando = [var for var in VARS if f"{var}:" not in corpo]
        assert faltando == [], f"tema {tema} sem {faltando}"
        assert "color-scheme:" in corpo
    # O padrao (sem `data-theme`) e o mesmo conjunto, para a primeira visita.
    raiz = _bloco(css, ":root")
    for var in VARS:
        assert f"{var}:" in raiz, f"padrao sem {var}"


def _luminancia(hexa: str) -> float:
    """Luminancia relativa (WCAG 2.x) de uma cor `#rrggbb`."""
    canais = [int(hexa[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canais]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contraste(a: str, b: str) -> float:
    la, lb = _luminancia(a), _luminancia(b)
    alto, baixo = max(la, lb), min(la, lb)
    return (alto + 0.05) / (baixo + 0.05)


def _cores_do_bloco(css: str) -> dict[str, str]:
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", css))


def test_contraste_dos_temas():
    """Todo texto dos temas passa 4.5:1 no pior fundo do proprio tema (AA).

    O bug que originou o teste: `golden-hour` usava `--accent` #eab308 como
    texto de `.pill.ok`/`.tag.ok` sobre fundo branco — **1.75:1**, ilegivel.
    A correcao separou os papeis da cor: `--accent` (preenchimento) e
    `--accent-txt` (texto). Um tema novo que so defina `--accent` cai aqui.
    """
    css = _temas_css()
    blocos = {f'[data-theme="{tema}"]': tema for tema in TEMAS}
    blocos[":root"] = "sistema escuro"
    falhas: list[str] = []
    for seletor, nome in blocos.items():
        cores = _cores_do_bloco(_bloco(css, seletor))
        if "bg" not in cores:
            continue
        fundos = [cores["bg"], cores["panel"], cores["panel2"]]
        for chave in ("fg", "dim", "accent-txt", "warn", "err"):
            assert chave in cores, f"{nome} sem --{chave}"
            pior = min(_contraste(cores[chave], fundo) for fundo in fundos)
            if pior < 4.5:
                falhas.append(f"{nome}/--{chave}: {pior:.2f}:1")
        # Texto sobre o preenchimento (botao primario, badge da etiqueta).
        pior = _contraste(cores["sobre-accent"], cores["accent"])
        if pior < 4.5:
            falhas.append(f"{nome}/--sobre-accent sobre --accent: {pior:.2f}:1")
        # A bolha do usuario tambem e texto sobre cor.
        pior = _contraste(cores["fg"], cores["user"])
        if pior < 4.5:
            falhas.append(f"{nome}/--fg sobre --user: {pior:.2f}:1")
    assert falhas == [], "contraste abaixo de 4.5:1 -> " + ", ".join(falhas)


def test_nenhuma_cor_solta_fora_dos_temas():
    """Cor literal em `index.html`/`control.css` escapa do seletor de tema."""
    caminhos = [
        INDEX,
        RAIZ / "aya" / "serve" / "static" / "control.css",
    ]
    for caminho in caminhos:
        texto = caminho.read_text(encoding="utf-8")
        soltas = [
            achado
            for achado in re.findall(r"#[0-9a-fA-F]{3,8}\b", texto)
            if achado.lower() not in {"#fff", "#ffffff"}
        ]
        assert soltas == [], f"{caminho.name}: cor fixa {soltas}"


# -------------------------------------------------------------- catalogo ---


class FakeTarget:
    """Target minimo para as rotas novas (catalogo, idiomas e chines)."""

    def __init__(self) -> None:
        self.chinese = False
        self.language = "zh"

    def health(self) -> dict[str, Any]:
        return {"model": "deepseek/flash", "session": "s1", "chinese": self.chinese}

    def sessions(self) -> list[dict[str, Any]]:
        return []

    def models(self) -> list[dict[str, Any]]:
        return []

    def switch_model(self, slug: str) -> list[str]:
        return []

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        return []

    def turn(self, text: str) -> str:
        return "r_1"

    def decide(self, request_id: str, decision: str) -> None:
        return None

    def abort(self) -> None:
        return None

    def set_chinese(self, enabled: bool) -> bool:
        self.chinese = bool(enabled)
        return self.chinese

    def set_language(self, key: str, enabled: bool | None = None) -> bool:
        chave = str(key or "").lower()
        if chave not in {"zh", "en", "fr"}:
            raise ValueError(f"idioma desconhecido: {key}")
        self.language = chave
        return self.set_chinese(True if enabled is None else bool(enabled))

    def echo_language(self) -> str:
        return self.language


def _pedir(
    base: str, metodo: str, caminho: str, *, corpo: dict[str, Any] | None = None
) -> tuple[int, Any]:
    """Adaptador local do `tests.http_de_teste.pedir` (2-tupla historica)."""
    r = pedir(base, metodo, caminho, corpo)
    return r.status, r.corpo


@pytest.fixture()
def servidor():
    alvo = FakeTarget()
    srv = ServeServer(alvo, RemoteUI(), host="127.0.0.1", port=0)  # type: ignore[arg-type]
    base = srv.start()
    try:
        yield alvo, base
    finally:
        srv.shutdown()


def test_commands_serve_o_catalogo(servidor):
    _, base = servidor
    status, corpo = _pedir(base, "GET", "/commands")
    assert status == 200
    comandos = corpo["commands"]
    assert [item["usage"] for item in comandos] == [
        item["usage"] for item in command_catalog.as_dicts()
    ]
    ajuda = next(item for item in comandos if item["usage"] == "/ajuda")
    assert ajuda["names"] == ["/ajuda", "/help"]
    assert ajuda["argument"] is False


def test_languages_lista_os_idiomas_de_eco(servidor):
    _alvo, base = servidor
    status, corpo = _pedir(base, "GET", "/languages")
    assert status == 200
    idiomas = corpo["languages"]
    assert [item["key"] for item in idiomas] == ["zh", "en", "fr"]
    assert [item["label"] for item in idiomas] == ["中文", "English", "Français"]
    assert idiomas[0]["current"] is True
    assert idiomas[0]["enabled"] is False
    # O idioma escolhido vem junto: a tela nao precisa cruzar `current`.
    assert corpo["language"] == "zh"


def test_language_escolhe_o_idioma_e_liga_o_eco(servidor):
    """Dialog "idiomas": `{key: "en"}` escolhe e liga; `enabled: false` desliga."""
    alvo, base = servidor
    status, corpo = _pedir(base, "POST", "/language", corpo={"key": "zh"})
    assert status == 200
    assert corpo["key"] == "zh" and corpo["chinese"] is True
    assert alvo.chinese is True
    assert corpo["languages"][0]["enabled"] is True

    status, corpo = _pedir(base, "POST", "/language", corpo={"key": "en"})
    assert status == 200 and corpo["language"] == "en"
    assert alvo.language == "en"
    current = [item for item in corpo["languages"] if item["current"]]
    assert [item["key"] for item in current] == ["en"]

    status, corpo = _pedir(base, "POST", "/language", corpo={"key": "en", "enabled": False})
    assert status == 200 and corpo["chinese"] is False
    assert alvo.chinese is False
    assert corpo["language"] == "en"


def test_language_desconhecido_e_400(servidor):
    _, base = servidor
    status, corpo = _pedir(base, "POST", "/language", corpo={"key": "de"})
    assert status == 400
    assert corpo["error"] == "bad_language"

    status, corpo = _pedir(base, "POST", "/language", corpo={})
    assert status == 400
    assert corpo["error"] == "empty_language"


def test_language_aceita_motor_antigo_sem_set_language(servidor):
    """Target antigo (so `set_chinese`) continua atendendo o dialog."""

    class Antigo(FakeTarget):
        set_language = None  # type: ignore[assignment]

    srv = ServeServer(Antigo(), RemoteUI(), host="127.0.0.1", port=0)  # type: ignore[arg-type]
    base = srv.start()
    try:
        status, corpo = _pedir(base, "POST", "/language", corpo={"key": "zh"})
        assert status == 200 and corpo["chinese"] is True
        # Motor antigo so conhece o chines: a lista cai nos tres do transporte,
        # mas trocar para ingles/frances continua 400.
        status, corpo = _pedir(base, "POST", "/language", corpo={"key": "fr"})
        assert status == 400
    finally:
        srv.shutdown()


# ------------------------------------------------------- motor de verdade ---


class _Cfg:
    def __init__(self) -> None:
        self.interface = type(
            "I", (), {"chinese_echo": False, "echo_language": "zh"}
        )()
        self.agent = type("A", (), {"model_slug": lambda self: "deepseek/flash"})()


class _Orch:
    """Orchestrator falso so com o que o eco de idiomas precisa."""

    def __init__(self, traducao: str = "你好 | nǐ hǎo") -> None:
        self.cfg = _Cfg()
        self.session_id = "s1"
        self.traducao = traducao
        self.chamadas: list[str] = []
        self.pedidos: list[tuple[str, str]] = []
        self.mode_name = "assistente"

    async def translate_zh(self, text: str) -> str:
        self.chamadas.append(text)
        return self.traducao

    async def translate_echo(self, text: str, lang: str | None = None) -> str:
        self.pedidos.append((text, lang or ""))
        return f"[{lang or 'zh'}] {text}"

    async def answer_once(self, text: str, **_: Any) -> str:
        return f"eco: {text}"


def _loop_em_thread() -> tuple[asyncio.AbstractEventLoop, Any]:
    import threading

    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    return loop, thread


def _drenar(ui: RemoteUI, limite: float = 3.0) -> list[dict[str, Any]]:
    """Todos os eventos emitidos em `limite` segundos (nada se perde)."""
    import time

    achados: list[dict[str, Any]] = []
    fim = time.time() + limite
    while time.time() < fim:
        while not ui.events.empty():
            achados.append(ui.events.get_nowait())
    return achados


def _de(eventos: list[dict[str, Any]], tipo: str) -> list[dict[str, Any]]:
    return [evento for evento in eventos if evento["type"] == tipo]


def test_eco_zh_so_com_o_interruptor_ligado():
    loop, thread = _loop_em_thread()
    try:
        orch = _Orch()
        ui = RemoteUI()
        alvo = OrchestratorTarget(orch, ui)
        alvo.attach_loop(loop)

        alvo.turn("bom dia")
        antes = _drenar(ui, limite=1.5)
        assert _de(antes, "run_finished")
        assert _de(antes, "zh") == []
        assert orch.chamadas == []

        alvo.set_chinese(True)
        alvo.turn("bom dia")
        depois = _drenar(ui, limite=2.0)
        ecos = _de(depois, "zh")
        assert [eco["role"] for eco in ecos] == ["user", "aya"]
        assert ecos[0]["traducao"] == "[zh] bom dia"
        # `lang` rotula a linha do eco na tela.
        assert {eco["lang"] for eco in ecos} == {"zh"}
        # A pergunta e a resposta passaram pelo tradutor do idioma escolhido.
        assert orch.pedidos == [("bom dia", "zh"), ("eco: bom dia", "zh")]
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=3)


def test_eco_em_ingles_usa_translate_echo():
    """O idioma escolhido chega ao tradutor e volta no evento, nao fixo em zh."""
    loop, thread = _loop_em_thread()
    try:
        orch = _Orch()
        ui = RemoteUI()
        alvo = OrchestratorTarget(orch, ui)
        alvo.attach_loop(loop)
        alvo.set_language("en")

        alvo.turn("bom dia")
        ecos = _de(_drenar(ui, limite=2.0), "zh")
        assert [eco["lang"] for eco in ecos] == ["en", "en"]
        assert [eco["traducao"] for eco in ecos] == ["[en] bom dia", "[en] eco: bom dia"]
        # `zh` continua sendo enviado: telas antigas nao quebram.
        assert all(eco["zh"] for eco in ecos)
        assert orch.pedidos == [("bom dia", "en"), ("eco: bom dia", "en")]
        assert orch.chamadas == []
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=3)


# ----------------------------------------------------------- motor menu ---


def test_reacao_da_aya_vira_selo_na_bolha_da_pessoa():
    """Reagir no web e um emoji colado na mensagem, nao uma bolha nova.

    O evento `reaction` chega pelo SSE no meio do turno; a tela tem de achar a
    mensagem do usuario (a da corrida atual ou a ultima do chat) e desenhar o
    selo ali, trocando o emoji se ela reagir de novo.
    """
    texto, _ = _html()
    assert 'case "reaction"' in texto
    assert "reagirNaBolha(evento.emoji)" in texto
    trecho = texto.split("function reagirNaBolha(")[1].split("/** Corpo da bolha")[0]
    # Alvo: a bolha local do envio, com fallback para a ultima do usuario.
    assert "estado.userLocal" in trecho
    assert '.msg.user' in trecho
    # Selo unico por bolha: reagir de novo troca o emoji, nao empilha.
    assert 'alvo.querySelector(".reacao")' in trecho
    assert "selo.textContent = texto(emoji)" in trecho
    # A reacao nao cria bolha: nada de `bolha(` dentro do helper.
    assert "bolha(" not in trecho


def test_reacao_nao_quebra_o_historico_redesenhado():
    """O selo e filho da bolha, entao `corpoDe` continua achando o texto."""
    texto, _ = _html()
    trecho = texto.split("function corpoDe(")[1].split("}")[0]
    assert 'querySelector(".corpo")' in trecho


# ------------------------------------------ criar automação pelo chat (sem F5)
def test_tela_de_automacoes_tem_o_campo_de_criar():
    """A criação pelo pedido é a rota barata: precisa de campo e status."""
    texto, coletor = _html()
    for ident in ("auto-nova", "auto-pedido", "auto-criar", "auto-nova-status"):
        assert ident in coletor.ids, ident
    # O status do retorno é anunciado (o motivo em português do parser).
    assert 'role="status"' in texto
    assert 'aria-describedby="auto-nova-status"' in texto


def test_criar_automacao_usa_a_rota_estruturada():
    """Zero token: a tela chama `/automations/create`, não um turno."""
    texto, _ = _html()
    assert 'api("/automations/create"' in texto
    assert "function criarAutomacaoDoPedido" in texto
    assert 'addEventListener("submit", criarAutomacaoDoPedido)' in texto


def test_card_de_automacoes_escuta_o_evento_e_ancora_a_nova():
    """O card redesenha pelo SSE e mostra a recém-criada (fora das 3 próximas)."""
    texto, _ = _html()
    assert 'case "automation":' in texto
    assert "estado.automacaoRecem" in texto
    # Uma recarga por vez: N eventos no mesmo turno não viram N requisições.
    assert "automacoesCarregando" in texto
    assert "function linhaDoCard" in texto


def test_recarga_do_card_de_automacoes_e_idempotente_no_turno():
    """Dois `carregarAutomacoes()` concorrentes reaproveitam a mesma promessa."""
    texto, _ = _html()
    trecho = texto[texto.index("async function carregarAutomacoes") :]
    trecho = trecho[: trecho.index("\n}\n") + 3]
    assert "if (estado.automacoesCarregando) return" in trecho
    assert "estado.automacoesCarregando = promessa" in trecho


def test_login_recarrega_as_telas_do_perfil_e_a_busca():
    """Sem F5: `#backlog` e o card do Second Brain só existem depois da sessão.

    `GET /views` e `GET /search` ficam atrás de `_autorizado()`: no boot sem
    sessão voltam 401 e o boot desiste (`carregarTelas` engole o erro). O
    login tem de refazer as duas chamadas, como já fazia com `/engine` e
    `/automations` — senão a tela do perfil e a busca do Second Brain só
    aparecem no F5.
    """
    texto, _ = _html()
    trecho = texto[texto.index('$("#login").addEventListener("close"') :]
    trecho = trecho[: trecho.index("\nasync function sair()") ]
    assert "await carregarTelas();" in trecho
    assert "pintarCardBusca();" in trecho
    # A ordem importa: a barra de telas e pintada depois (pintarTelaAtual,
    # que ja existe) para nao ficar com o menu do boot sem `#backlog`.
    assert trecho.index("await carregarTelas();") < trecho.index("pintarTelaAtual();")
