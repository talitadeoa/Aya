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
import http.client
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

import aya
from aya.controller import command_catalog
from aya.interface.remote import RemoteUI
from aya.serve.app import OrchestratorTarget
from aya.serve.server import ServeServer

# O motor e' este proprio repo: os assets vem do pacote instalado.
MOTOR = Path(aya.__file__).resolve().parent
# Raiz deste repo (motor): o harness do `.js` da tela.
RAIZ = Path(__file__).resolve().parent.parent
INDEX = MOTOR / "serve" / "static" / "index.html"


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


def test_botoes_novos_do_header():
    texto, _ = _html()
    for botao in ("btn-sessoes", "btn-nova", "btn-idiomas"):
        assert f'id="{botao}"' in texto
    # O atual de cada lista continua sendo o alvo do `showModal`.
    assert 'dialog id="sessoes"' in texto
    assert 'dialog id="idiomas"' in texto
    # O botao 中文 fixo saiu: quem escolhe o idioma e o dialog.
    assert 'id="btn-chines"' not in texto


def test_card_do_aside_e_um_primitivo_so():
    """Os quatro cards da coluna lateral usam `.cartao` (`ui.css`).

    Cada um tinha o proprio nome de classe e o proprio desenho: `cartao-motor`
    (raio 10, padding 10, fundo `--bg`), `backlog-card` (raio 12, padding 12,
    fundo `--panel`). Na mesma coluna, as bordas e os recuos nao alinhavam.
    O cabecalho e `.topo` (seta + `.titulo` + `.resumo`), e o corpo `.corpo`.
    """
    from aya.serve import web

    bruto, _ = web.static_asset("ui.css")  # type: ignore[misc]
    css = bruto.decode("utf-8")
    for regra in (".cartao {", ".cartao.recolhido {", ".cartao .topo {",
                  ".cartao .topo .titulo {", ".cartao .topo .resumo {",
                  ".cartao .corpo {"):
        assert regra in css, regra
    # O titulo nao estica: `flex: 1` fazia o backlog virar "B..." e ceder
    # espaco para a contagem.
    trecho = css.split(".cartao .topo .titulo {")[1].split("}")[0]
    assert "flex: 0 1 auto;" in trecho
    assert "flex: 1;" not in trecho

    texto, _ = _html()
    js, _ = web.static_asset("shared.js")
    js = js.decode("utf-8")
    # O construtor e o unico lugar que monta o card: ordem fixa
    # `seta · titulo · resumo · acoes`, com o titulo como alvo de abrir.
    assert "function cartao(opcoes = {})" in js
    assert "window.Aya = { api, auth, cartao, el, header, instances, seta, temas, texto };" in js
    trecho = js.split("function cartao(opcoes = {})")[1].split("/* ------------------------------------------------------------------- header */")[0]
    for parte in ("seta(aberto, aoAlternar, titulo)", "cabecalho.append(alvo)", "acoes.flat(Infinity)"):
        assert parte in trecho, parte
    assert 'alvo.setAttribute("role", "button")' in trecho
    assert 'alvo.setAttribute("tabindex", "0")' in trecho
    # O nome antigo nao volta, e nenhum card monta o proprio cabecalho.
    assert "cartao-motor" not in texto
    assert "cartao-motor" not in js
    for chamada in ("window.Aya.cartao({", "header.cartao("):
        assert chamada in texto, chamada

    from aya import capabilities

    capabilities.ensure_loaded()
    assert list(capabilities.views().get("views") or []) == []
    # A tela de pendencias passou para o motor (`static/pendencias.js`): ela
    # usa o MESMO construtor de card, e o perfil nao publica mais `backlog.js`.
    nucleo = web.static_asset("pendencias.js")
    assert nucleo is not None
    js = nucleo[0].decode("utf-8")
    assert "return cartao({" in js
    assert 'id: "pendencias-card",' in js
    assert 'class: "topo abrir"' not in js
    assert web.profile_asset("backlog.js") is None


def test_camada_de_forma_compartilhada():
    """`ui.css` e o lugar unico de forma/tipografia das DUAS telas.

    O que estava duplicado (`.pill`, `.tag`, `.card`, `.campo`, `dialog`,
    `.seta`) divergiu em silencio: raio 8 vs 9, fonte 12 vs 12.5. O contrato:
    o arquivo existe, e servido nas duas allowlists, linkado nas duas paginas
    DEPOIS do `themes.css` (cor primeiro, forma depois) e traz os tokens.
    """
    from aya.serve import web

    assert "ui.css" in web.STATIC_ASSETS
    assert "ui.css" in web.CONTROL_ASSETS
    for pagina in (INDEX, MOTOR / "serve" / "static" / "control.html"):
        texto = pagina.read_text(encoding="utf-8")
        assert 'href="/static/ui.css"' in texto
        assert texto.index("themes.css") < texto.index("ui.css")
    bruto, tipo = web.static_asset("ui.css")  # type: ignore[misc]
    css = bruto.decode("utf-8")
    assert tipo.startswith("text/css")
    for token in ("--raio:", "--raio-p:", "--gap:", "--fs-xs:", "--altura-controle:"):
        assert token in css, token
    # Os componentes que as duas telas usam moram AQUI, nao na pagina.
    for componente in (".pill {", ".tag {", "dialog {", ".seta {", ".campo {"):
        assert componente in css, componente
    # A pagina nao redefine o que a camada compartilhada ja define (era a
    # duplicacao que fez as duas telas divergirem).
    texto, _ = _html()
    assert ".pill.ok {" not in texto.split("</style>")[0]
    assert "dialog::backdrop" not in texto.split("</style>")[0]


def test_controle_do_header_tem_uma_altura_so():
    """Pilula, seletor e botoes do header alinham por `--altura-controle`.

    Em 1280px a mesma linha misturava 24px (`.pill`), 26px (nav) e 34px
    (`parar`/`token`): o topo parecia serrilhado.
    """
    from aya.serve import web

    bruto, _ = web.static_asset("ui.css")  # type: ignore[misc]
    css = bruto.decode("utf-8")
    assert "--altura-controle: 26px;" in css
    assert "height: var(--altura-controle)" in css

    texto, _ = _html()
    estilo = texto.split("</style>")[0]
    assert "header .acoes > button {" in estilo
    assert "height: var(--altura-controle)" in estilo


def test_barra_de_telas_so_no_celular():
    """A nav de telas existe SO quando o aside some (`<= 820px`).

    No desktop ela era um chip no vao entre a instancia e as acoes: enchia
    espaco com o que os cards do aside ja fazem. No celular e o unico caminho
    para `#automacoes` e para as telas do perfil — por isso nao pode sumir.
    """
    texto, coletor = _html()
    assert "telas" in coletor.ids
    assert 'id="telas"' in texto
    assert 'aria-label="telas"' in texto
    estilo = texto.split("</style>")[0]
    # Escondida por padrao, visivel no breakpoint do aside.
    assert "#telas { display: none;" in estilo
    assert "#telas { display: flex; order: 10;" in estilo
    # O botao do chat e a tela atual saem do JS (nao ha markup fixo por tela).
    assert "function pintarTelas()" in texto
    assert 'aria-current", "page"' in texto
    for tela in ('rotulo: "chat"', 'rotulo: "automações"'):
        assert tela in texto, tela
    # O botao "voltar ao chat" da tela de automacoes saiu: a nav assume.
    assert 'id="btn-chat"' not in texto


def test_titulo_dos_cards_do_aside_e_o_mesmo():
    """Motor, automacoes, Second Brain e backlog usam `.titulo`.

    Antes o backlog vinha 14px/negrito e os outros `12px` cinza fraco: a mesma
    coluna com tres hierarquias e a sensacao de desalinhamento.
    """
    from aya import capabilities
    from aya.serve import web

    texto, _ = _html()
    js, _ = web.static_asset("shared.js")
    js = js.decode("utf-8")
    # Um unico lugar desenha o titulo (o construtor); os cards so passam o
    # texto. Antes cada um tinha o proprio degrau de fonte.
    assert 'el("span", { class: "titulo" }, titulo || "")' in js
    assert 'titulo: "motor"' in js
    assert 'titulo: "automações"' in texto
    assert 'titulo: "Second Brain"' in texto

    # A tela de pendencias e do NUCLEO: o modulo mora em
    # `aya/serve/static/pendencias.js` e nao aparece em `/views` (que so
    # publica tela de perfil; sem perfil, fica vazio).
    capabilities.ensure_loaded()
    assert all(item.get("script") != "backlog.js" for item in web.views())


def test_tela_de_automacoes_no_html():
    """O card do aside ABRE a tela propria (`#automacoes`), sem dialog.

    O desenho mudou de "dialog somente leitura" para tela com checkbox: o
    contrato agora e o hash (F5/voltar do navegador), os alvos da tela e a
    leitura/escrita das mesmas rotas do motor. O botao do header saiu (a linha
    do topo estava cheia): quem navega e o card `#automacoes` do aside.
    """
    texto, coletor = _html()
    assert 'id="btn-automacoes"' not in texto
    assert 'id="view-automacoes"' in texto
    assert 'id="view-chat"' in texto
    assert 'dialog id="automacoes-dialog"' not in texto
    assert "automacoes" in coletor.ids
    # O card do aside chama a navegacao (pelo hash), nao `showModal`.
    assert '"#automacoes").addEventListener("click", () => irParaTela("#automacoes"))' in texto
    assert '"#automacoes": "automacoes"' in texto
    assert 'hashchange' in texto
    # Le o mesmo JSON do painel e nao inventa status.
    assert 'api("/automations")' in texto
    for estado in ("scheduled", "missed", "paused", "failed"):
        assert estado in texto
    # Checkbox de cada rotina e da proatividade gravam no motor.
    assert 'api("/automations/set"' in texto
    assert 'api("/proactive"' in texto
    # Status em portugues (o pedido era "se falhou ou se deu certo").
    assert '"deu certo"' in texto and '"não rodou"' in texto


def test_rotinas_continuas_na_tela_de_automacoes():
    """A mesma tela mostra as duas familias: automacao (janela) e rotina (gatilho).

    O contrato: a secao existe, cada rotina tem checkbox (ativar/desativar) e,
    quando `runnable`, o "rodar agora"; e as duas familias escrevem pelas MESMAS
    rotas do motor (`/automations/set` e `/automations/run`).
    """
    texto, coletor = _html()
    assert 'id="auto-rotinas"' in texto
    assert "auto-rotinas" in coletor.ids
    # Uma linha por rotina, com o gatilho vindo do servidor (nao do JS).
    assert "function linhaRotina(item)" in texto
    assert "trigger_label" in texto
    # Checkbox de ativar/desativar para TODAS as rotinas.
    assert "onchange: (evento) => alternarRotina(item, evento.target)" in texto
    # "rodar agora" so nas que tem handler.
    assert "item.runnable" in texto
    assert "onclick: (evento) => rodarRotina(item, evento.currentTarget)" in texto
    # Mesmas rotas: rotina e automacao compartilham a escrita.
    assert 'api("/automations/set"' in texto
    assert 'api("/automations/run"' in texto
    # Status novos existem no mapa da tela (sem "undefined" na etiqueta).
    for estado in ("active", "paused", "disabled", "error"):
        assert estado in texto
    # O motivo do servidor aparece (config desligada / worker parado).
    assert "item.reason" in texto
    # O resumo do cabecalho conta as duas familias.
    assert "routines_summary" in texto
    assert "rotinas ativas" in texto


def test_telas_do_perfil_sao_declaradas_pelo_registro():
    """Tela propria deixou de ser markup fixo: o perfil a publica em /views.

    O nucleo garante o mecanismo (hash -> tela -> container `data-view`, o
    modulo importado de `/static/<script>`) e a rota `GET /views`; o conteudo
    (`backlog`, `agenda`, o que for) vem do perfil — o `index.html` nao tem
    markup, CSS nem funcao com nome de assunto pessoal.
    """
    texto, _ = _html()
    assert 'function telaAtual()' in texto
    # As telas do NUCLEO (automacoes e pendencias) estao no mapa do hash.
    assert '"#automacoes": "automacoes"' in texto
    assert '"#pendencias": "pendencias"' in texto
    assert "let telasDoPerfil = {};" in texto
    assert 'await carregarTelas();' in texto
    assert 'api("/views")' in texto
    assert 'data-view' in texto
    assert 'id="view-perfil"' in texto
    # O modulo do perfil e importado e recebe o contrato minimo.
    assert 'await import("/static/" + encodeURIComponent(item.script))' in texto
    for gancho in ("montar", "render", "card", "evento", "estilo", "botao"):
        assert f"modulo.{gancho}" in texto, f"contrato do modulo sem `{gancho}`"
    # Sem markup nem funcao de backlog: so o slot generico e o evento repassado.
    assert 'id="backlog-card"' not in texto
    assert "function backlog" not in texto
    assert 'id="view-slots"' in texto
    assert 'eventoDaTelaDoPerfil("backlog", evento)' in texto


def test_rota_views_serve_o_modulo_do_perfil(servidor, tmp_path):
    """`GET /views` + `/static/<script>` entregam a tela real do perfil.

    O contrato do web so fecha quando as duas pontas combinam: a rota lista a
    tela e o asset sai do **diretorio do perfil** (nao de `static/` do nucleo),
    com tipo de modulo (`text/javascript`).

    A tela de pendencias saiu daqui (e' do motor), entao o teste publica uma
    tela de perfil de verdade num diretorio temporario: o mecanismo continua
    o mesmo e precisa seguir provado.
    """
    from aya import capabilities
    from aya.capabilities import Capability

    pasta = tmp_path / "telas"
    pasta.mkdir()
    (pasta / "teste.js").write_text(
        "export function montar() {}\nexport function render() {}\n",
        encoding="utf-8",
    )
    capabilities.clear()
    capabilities.register(
        Capability(
            id="tela_de_teste",
            views={
                "dir": str(pasta),
                "views": [
                    {"id": "teste", "hash": "#teste", "title": "Teste", "script": "teste.js"}
                ],
            },
        )
    )
    try:
        _alvo, base = servidor
        status, corpo = _pedir(base, "GET", "/views")
        assert status == 200
        telas = corpo["views"]
        assert [item["id"] for item in telas] == ["teste"]
        script = telas[0]["script"]
        status, texto_js = _pedir(base, "GET", f"/static/{script}")
        assert status == 200
        assert "export function montar" in texto_js.decode("utf-8")
        # Arquivo que o registro nao declarou continua 404 (allowlist do perfil).
        status, _ = _pedir(base, "GET", "/static/../aya/config.py")
        assert status == 404
    finally:
        capabilities.clear()


def test_o_perfil_nao_publica_mais_a_tela_de_pendencias():
    """A tela (e o backend) de pendencias sao do NUCLEO, nao do perfil.

    O `.js` mora em `aya/serve/static/pendencias.js` e o `index.html` o importa
    em `carregarPendencias()`; aqui (sem perfil) `VIEWS` fica vazio e
    `Capability.views` nao declara `backlog`. Quem exercita o modulo (harness
    do Node incluido) e' a suite do motor.
    """
    from aya import capabilities
    from aya.serve import web

    capabilities.ensure_loaded()
    assert capabilities.views() == {}
    assert web.views() == []
    assert web.profile_asset("backlog.js") is None
    assert web.static_asset("pendencias.js") is not None


def test_rota_views_lista_o_que_o_perfil_instalou():
    """`GET /views` publica so o que o registro do perfil declarou."""
    from aya import capabilities
    from aya.capabilities import Capability
    from aya.serve import web

    capabilities.clear()
    try:
        assert web.views() == []
        capabilities.register(
            Capability(
                id="tela_teste",
                views={
                    "views": [
                        {
                            "id": "backlog",
                            "hash": "#backlog",
                            "title": "Backlog",
                            "script": "personal.js",
                        },
                        {"id": "", "hash": "#x"},  # invalido: sem id
                    ]
                },
            )
        )
        assert web.views() == [
            {"id": "backlog", "hash": "#backlog", "title": "Backlog", "script": "personal.js"}
        ]
        # Asset: so o que o registro declarou, nunca caminho vindo da URL.
        assert web.profile_asset("personal.js") is None  # arquivo nao existe
        assert web.profile_asset("../../etc/passwd") is None
        assert web.profile_asset("shared.js") is None
    finally:
        capabilities.clear()




def test_js_das_duas_telas_tem_sintaxe_valida(tmp_path):
    """Erro de sintaxe no JS nao aparece no pytest: `node --check` pega.

    O `control.js` ja nasceu com uma chave a mais (o panel das rotinas ficou
    fora da funcao) e o contrato textual continuou verde. Sem node instalado o
    teste e pulado: o CI nao depende dele.
    """
    import re
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node nao instalado")

    from aya.serve import web

    arquivos: list[tuple[str, str]] = []
    texto, _ = _html()
    for indice, bloco in enumerate(re.findall(r"<script[^>]*>(.*?)</script>", texto, re.S)):
        arquivos.append((f"index.html:{indice}", bloco))
    for nome in ("control.js", "shared.js"):
        bruto, _tipo = web.control_asset(nome)  # type: ignore[misc]
        arquivos.append((nome, bruto.decode("utf-8")))
    # Os `.js` que o perfil publica em `Capability.views` sao modulos: um erro
    # de sintaxe ali derruba a tela inteira sem o pytest ver.
    from aya import capabilities

    capabilities.ensure_loaded()
    for item in web.views():
        achado = web.profile_asset(str(item.get("script") or ""))
        if achado is not None:
            arquivos.append((str(item["script"]), achado[0].decode("utf-8")))

    for nome, conteudo in arquivos:
        # `node --check` decide o parser pela extensao: sempre `.js`.
        caminho = tmp_path / (nome.replace(":", "_").replace("/", "_") + ".js")
        caminho.write_text(conteudo, encoding="utf-8")
        resultado = subprocess.run(
            [node, "--check", str(caminho)], capture_output=True, text=True
        )
        assert resultado.returncode == 0, f"{nome}: {resultado.stderr[:600]}"


def test_el_achata_listas_de_filhos():
    """`el("div", {}, [a, b])` precisa virar filhos, nao `[object ...]`."""
    from aya.serve import web

    bruto, _ = web.static_asset("shared.js")  # type: ignore[misc]
    js = bruto.decode("utf-8")
    assert "filhos.flat(Infinity)" in js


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


def test_modo_voz_grava_wav_no_navegador():
    """Microfone do navegador: getUserMedia -> WAV 16-bit -> /voice/upload."""
    texto, _ = _html()
    assert "navigator.mediaDevices.getUserMedia" in texto
    assert 'api("/voice/upload"' in texto
    assert '"Content-Type": "audio/wav"' in texto
    # WAV de verdade: cabecalho RIFF/WAVE e PCM 16-bit mono 16 kHz.
    assert 'texto(0, "RIFF")' in texto and 'texto(8, "WAVE")' in texto
    assert "VOZ_WAV_HZ = 16000" in texto and "new Int16Array" in texto
    # A origem do audio vem do motor (`GET /voice` -> `source`).
    assert 'dados.source === "server" ? "server" : "browser"' in texto
    assert 'voz.fonte === "browser"' in texto
    # A rota antiga continua existindo (microfone do servidor).
    assert '/voice/listen' in texto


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


def test_paleta_de_comandos_no_html():
    texto, _ = _html()
    assert 'id="comandos"' in texto
    assert " filtrarComandos()" in texto.replace("\n", " ") or "filtrarComandos()" in texto
    # Enter/Tab/setas tratados antes do envio.
    for tecla in ("ArrowDown", "ArrowUp", "Tab", "Escape"):
        assert f'"{tecla}"' in texto


def test_icone_da_aya_nas_duas_telas():
    """O mesmo PNG e o favicon do chat e do painel (sem arquivo duplicado)."""
    from aya.serve import web

    assert web.ICON_PATH.is_file()
    assert "icon.png" in web.STATIC_ASSETS
    assert "icon.png" in web.CONTROL_ASSETS
    conteudo, tipo = web.icon()
    assert tipo == "image/png"
    assert conteudo.startswith(b"\x89PNG")
    for pagina in (INDEX, MOTOR / "serve" / "static" / "control.html"):
        texto = pagina.read_text(encoding="utf-8")
        assert 'rel="icon"' in texto
        assert "/static/icon.png" in texto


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
    return (MOTOR / "serve" / "static" / "themes.css").read_text(encoding="utf-8")


def _bloco(css: str, seletor: str) -> str:
    """Corpo do primeiro bloco `seletor { ... }` do CSS (sem as chaves)."""
    achado = re.search(re.escape(seletor) + r"\s*\{([^}]*)\}", css)
    assert achado is not None, f"bloco {seletor} ausente"
    return achado.group(1)


def test_themes_servido_nas_duas_telas():
    """Chat e painel apontam para o MESMO `/static/themes.css`."""
    from aya.serve import web

    assert "themes.css" in web.STATIC_ASSETS
    assert "themes.css" in web.CONTROL_ASSETS
    for pagina in (INDEX, MOTOR / "serve" / "static" / "control.html"):
        texto = pagina.read_text(encoding="utf-8")
        assert "themes.css" in texto
        # O tema e aplicado antes do primeiro paint (senao a pagina pisca).
        assert 'localStorage.getItem("aya.tema")' in texto
    # A pagina do painel nao mora em `static/`: o pedido vai para o prefixo do
    # control (`/static/` continua atendendo os dois por causa do `_asset`).
    assert 'href="/static/themes.css"' in INDEX.read_text(encoding="utf-8")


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


def test_seletor_de_tema_em_shared_js():
    """O seletor e um componente so (`Aya.temas`), montado nas duas telas.

    Ele grava `aya.tema` no `localStorage` e o valor "sistema" remove o
    atributo (o CSS volta ao `prefers-color-scheme`).
    """
    from aya.serve import web

    js, _ = web.static_asset("shared.js")
    texto = js.decode("utf-8")
    assert 'const CHAVE_TEMA = "aya.tema"' in texto
    assert "const temas = {" in texto
    for trecho in ("aplicar(id)", "escolher(id)", "seletor()", "delete raiz.dataset.theme"):
        assert trecho in texto, trecho
    # So os temas que existem no CSS entram na lista (id e o rotulo).
    css = _temas_css()
    for tema in TEMAS:
        assert f'id: "{tema}"' in texto
        assert f'[data-theme="{tema}"]' in css
    # As duas paginas tem o slot e o boot que encaixa o `<select>`.
    assert 'id="slot-tema"' in INDEX.read_text(encoding="utf-8")
    assert 'id="slot-tema"' in (
        MOTOR / "serve" / "static" / "control.html"
    ).read_text(encoding="utf-8")


def test_nenhuma_cor_solta_fora_dos_temas():
    """Cor literal em `index.html`/`control.css` escapa do seletor de tema."""
    caminhos = [
        INDEX,
        MOTOR / "serve" / "static" / "control.css",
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
    host, porta = base.removeprefix("http://").split(":")
    conexao = http.client.HTTPConnection(host, int(porta), timeout=10)
    dados = json.dumps(corpo).encode() if corpo is not None else None
    cabecalhos = {"Content-Type": "application/json"} if dados else {}
    conexao.request(metodo, caminho, body=dados, headers=cabecalhos)
    resposta = conexao.getresponse()
    bruto = resposta.read()
    conexao.close()
    try:
        return resposta.status, json.loads(bruto)
    except ValueError:
        return resposta.status, bruto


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


def test_chinese_liga_e_desliga_no_motor(servidor):
    alvo, base = servidor
    status, corpo = _pedir(base, "POST", "/chinese", corpo={"enabled": True})
    assert status == 200
    assert corpo == {"ok": True, "chinese": True}
    assert alvo.chinese is True

    status, corpo = _pedir(base, "GET", "/engine")
    assert status == 200
    assert corpo["chinese"] is True

    status, corpo = _pedir(base, "POST", "/chinese", corpo={"enabled": False})
    assert status == 200 and corpo["chinese"] is False
    assert alvo.chinese is False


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


def test_engine_traz_a_lista_de_idiomas(servidor):
    """O botao "idiomas" so aparece se `/engine` disser que ha idioma.

    Antes ele era preenchido por `pintarMotor` sem `languages` e ficava
    escondido ate alguem abrir o dialog — que era o proprio botao.
    """
    _, base = servidor
    status, corpo = _pedir(base, "GET", "/engine")
    assert status == 200
    assert [item["key"] for item in corpo["languages"]] == ["zh", "en", "fr"]
    assert corpo["language"] == "zh"
    assert corpo["chinese"] is False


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


def test_language_frances_troca_o_idioma_do_eco(servidor):
    """O dialog tambem oferece frances (nao e mais so o chines)."""
    alvo, base = servidor
    status, corpo = _pedir(base, "POST", "/language", corpo={"key": "fr"})
    assert status == 200
    assert corpo["language"] == "fr" and corpo["chinese"] is True
    assert alvo.language == "fr"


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


def test_chinese_sem_suporte_no_motor_e_400():
    class SemChines(FakeTarget):
        set_chinese = None  # type: ignore[assignment]

    srv = ServeServer(SemChines(), RemoteUI(), host="127.0.0.1", port=0)  # type: ignore[arg-type]
    base = srv.start()
    try:
        status, corpo = _pedir(base, "POST", "/chinese", corpo={"enabled": True})
        assert status == 400
        assert corpo["error"] == "chinese_failed"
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


def test_eco_zh_nao_derruba_o_turno_quando_a_traducao_falha():
    loop, thread = _loop_em_thread()

    class Quebrado(_Orch):
        async def translate_echo(self, text: str, lang: str | None = None) -> str:
            raise RuntimeError("sem rede")

    try:
        ui = RemoteUI()
        alvo = OrchestratorTarget(Quebrado(), ui)
        alvo.attach_loop(loop)
        alvo.set_chinese(True)
        alvo.turn("oi")
        eventos = _drenar(ui, limite=2.0)
        fim = _de(eventos, "run_finished")
        assert fim and fim[0]["ok"] is True
        assert _de(eventos, "zh") == []
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=3)


def test_languages_e_set_language_no_motor_de_verdade():
    orch = _Orch()
    alvo = OrchestratorTarget(orch, RemoteUI())
    idiomas = alvo.languages()
    assert [item["key"] for item in idiomas] == ["zh", "en", "fr"]
    assert idiomas[0]["enabled"] is False
    assert alvo.echo_language() == "zh"
    assert alvo.set_language("zh") is True
    assert orch.cfg.interface.chinese_echo is True
    assert alvo.languages()[0]["enabled"] is True
    assert alvo.set_language("en") is True
    assert orch.cfg.interface.echo_language == "en"
    assert alvo.echo_language() == "en"
    assert [item["key"] for item in alvo.languages() if item["current"]] == ["en"]
    assert alvo.set_language("en", False) is False
    with pytest.raises(ValueError):
        alvo.set_language("de")


def test_motor_antigo_com_echo_language_invalido_cai_no_chines():
    orch = _Orch()
    orch.cfg.interface.echo_language = "klingon"
    alvo = OrchestratorTarget(orch, RemoteUI())
    assert alvo.echo_language() == "zh"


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


def test_eco_em_frances_com_motor_antigo_nao_traduz():
    """Motor que so tem `translate_zh` nao inventa ingles/frances."""

    class SoChines(_Orch):
        translate_echo = None  # type: ignore[assignment]

    loop, thread = _loop_em_thread()
    try:
        orch = SoChines()
        ui = RemoteUI()
        alvo = OrchestratorTarget(orch, ui)
        alvo.attach_loop(loop)
        alvo.set_language("fr")
        alvo.turn("bom dia")
        eventos = _drenar(ui, limite=1.5)
        assert _de(eventos, "zh") == []
        assert orch.chamadas == []
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=3)


def test_set_chinese_le_a_configuracao_do_motor():
    orch = _Orch()
    alvo = OrchestratorTarget(orch, RemoteUI())
    assert alvo.chinese() is False
    assert alvo.set_chinese(True) is True
    assert orch.cfg.interface.chinese_echo is True
    assert alvo.chinese() is True
    assert alvo.set_chinese(False) is False
    assert alvo.chinese() is False


def test_painel_control_lista_as_rotinas():
    from aya.serve import web

    bruto, _ = web.control_asset("control.js")  # type: ignore[misc]
    js = bruto.decode("utf-8")
    assert "Rotinas contínuas" in js
    assert "dados.routines" in js
    assert "trigger_label" in js


def test_tela_de_pendencias_e_do_motor():
    """A tela e' do NUCLEO: o motor serve `/static/pendencias.js`.

    Antes ela vinha do perfil (`aya_personal/web/backlog.js`, publicado em
    `Capability.views`); sem perfil, nao havia card nem view `#pendencias`. O
    modulo agora mora no motor e a suite de la o exercita (harness do Node
    incluido). Aqui so' se prova que o perfil nao publica mais a tela.
    """
    from aya import capabilities
    from aya.serve import web

    capabilities.ensure_loaded()
    assert web.views() == []
    assert web.profile_asset("backlog.js") is None
    assert web.static_asset("pendencias.js") is not None


# ----------------------------------------------------------- motor menu ---


def test_card_do_motor_abre_o_menu():
    """O card do aside E o botao de provedor/modelo/chave/raciocinio.

    O header ficou sem `modelo`, `provedor`, `chave` (poluiam a linha); quem
    oferece o seletor e o card "motor" do aside, via dialog `#motor-config`.
    """
    from aya.serve import web

    texto, coletor = _html()
    for removido in ("#modelo", "#provedor", "#chave"):
        assert f'id="{removido[1:]}"' not in texto
    assert "motor-config" in coletor.ids
    # Os quatro controles do menu.
    for alvo in ("motor-provider", "motor-model", "motor-chave", "motor-thinking"):
        assert alvo in coletor.ids, alvo
    # O menu abre pelo TITULO (o construtor deixa o alvo clicavel por teclado);
    # o card inteiro deixou de ser botao, para nao roubar o clique da seta.
    assert "aoAbrir: abrirMotor" in texto
    js, _ = web.static_asset("shared.js")
    js = js.decode("utf-8")
    assert 'alvo.setAttribute("role", "button")' in js
    assert 'evento.key !== "Enter"' in js
    # As rotas do motor existem como chamadas na tela.
    for rota in ('"/switching"', '"/provider"', '"/provider/key/"', '"/thinking"'):
        assert rota in texto, rota


def test_menu_do_motor_sem_saida_pela_api(servidor):
    """`GET /switching` responde 503 num motor sem Control Center.

    A tela trata o erro sem derrubar o chat: `abrirMotor` fecha o dialog e
    mostra um aviso. O contrato testavel no HTML e o `catch` explicito.
    """
    texto, _ = _html()
    trecho = texto.split("async function abrirMotor")[1].split("function pintarThinking")[0]
    assert "catch (erro)" in trecho
    assert "dialogo.close()" in trecho


def test_raciocinio_tem_os_mesmos_niveis_do_servidor():
    """O fallback do `shared.js` nao pode divergir de `THINKING_LEVELS`."""
    from aya.config import THINKING_LEVELS
    from aya.serve import web

    js, _ = web.static_asset("shared.js")
    texto = js.decode("utf-8")
    trecho = texto.split("const THINKING = [")[1].split("];")[0]
    for nivel in THINKING_LEVELS:
        assert f'key: "{nivel}"' in trecho, nivel
    assert 'key: ""' in trecho  # padrao do provedor


def test_historico_redesenha_o_raciocinio_do_turno():
    """Ao abrir/trocar de sessao, o raciocinio volta recolhido acima da resposta.

    O servidor manda `reasoning` em cada turno (`GET /history`) e a tela usa o
    mesmo bloco do turno ao vivo -- sem isso o pensamento sumia no F5.
    """
    texto, _ = _html()
    trecho = texto.split("function desenharHistorico(")[1].split("async function abrirSessoes")[0]
    assert "turno.reasoning" in trecho
    assert "blocoRaciocinio(chat, raciocinio)" in trecho
    # Um unico construtor do bloco: o turno ao vivo e o historico dividem.
    assert texto.count("function blocoRaciocinio(") == 1
    assert 'case "reasoning"' in texto


def test_cartao_do_motor_mostra_rotulo_e_raciocinio():
    from aya.serve import web

    js, _ = web.static_asset("shared.js")
    texto = js.decode("utf-8")
    trecho = texto.split("cartao(engine, opcoes = {})")[1].split("thinking: THINKING")[0]
    assert "dados.provider_label" in trecho
    assert "raciocínio" in trecho
    # Titulo e resumo vem do construtor comum (`cartao({...})`), nao de um
    # cabecalho proprio: antes era "nome dica" aqui e "nome" 14px no backlog.
    assert "return cartao({" in trecho
    assert 'titulo: "motor"' in trecho
    assert "motor · trocar" not in trecho
    # O cartao recolhe pela seta (`opcoes.aberto`), sem perder o clique do
    # menu: quem desenha a seta e o construtor comum.
    assert "opcoes.aberto" in trecho
    assert "aoAlternar: opcoes.aoAlternar" in trecho


def test_cards_do_aside_tem_seta_de_recolher():
    """Todo card do aside recolhe pela seta, e o redesenho do SSE nao reabre.

    O contrato: um unico componente de seta (`Aya.seta`, `aria-expanded`,
    `stopPropagation` para nao disparar o clique que abre a tela) e o estado
    de aberto/fechado em `estado.cards`, consultado na hora de desenhar.
    """
    from aya.serve import web

    js, _ = web.static_asset("shared.js")
    texto_js = js.decode("utf-8")
    assert "function seta(aberto, aoAlternar, rotulo = \"\")" in texto_js
    assert '"aria-expanded": aberto ? "true" : "false"' in texto_js
    assert "evento.stopPropagation()" in texto_js
    assert "window.Aya = { api, auth, cartao, el, header, instances, seta, temas, texto };" in texto_js

    texto, coletor = _html()
    assert "cards: { motor: true, automacoes: true, busca: true }" in texto
    assert "function alternarCard(id)" in texto
    # Motor e automacoes consultam o estado ao desenhar (nao no clique).
    assert 'estado.cards.motor !== false' in texto
    assert 'estado.cards.automacoes !== false' in texto
    assert "function pintarCardAutomacoes()" in texto
    # O card de busca tambem recolhe, pelo mesmo construtor. O corpo vive num
    # `<template>` (o input nao e recriado a cada redesenho: recriar perdia o
    # texto digitado e o foco no meio da busca).
    assert "busca-card" in coletor.ids and "busca-modelo" in coletor.ids
    assert "function pintarCardBusca()" in texto
    assert "function corpoBusca()" in texto
    assert 'document.getElementById("busca-modelo")' in texto
    # A seta e um <button> dentro do cabecalho: clique nela nao navega.
    assert 'evento.target.closest("button.seta")' in texto


def test_painel_tem_seletor_de_provedor_chave_e_raciocinio():
    """`control/static/control.js`: mesmas rotas do chat, na aba de modelos.

    A tela do painel nao inventa caminho: provedor/chave/raciocinio passam por
    `/control/api/provider`, `/control/api/provider-key/<nome>` e
    `/control/api/thinking`, que delegam ao MESMO `Orchestrator` do `/modelo`.
    """
    from aya.serve import web

    js, _ = web.control_asset("control.js")
    texto = js.decode("utf-8")
    for rota in ('"/provider"', "/provider-key/", '"/thinking"', '"/model"'):
        assert rota in texto, rota
    # O seletor de provedor sai de `providers.providers` (label humano), nao de
    # uma lista escrita na tela.
    assert "presets.map((p) => el(\"option\"" in texto
    assert "p.label || p.name" in texto
    # O nivel vem do servidor (opcoes + atual), nao de constante local.
    assert "thinking.options" in texto
    assert "dados.providers.thinking" in texto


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
