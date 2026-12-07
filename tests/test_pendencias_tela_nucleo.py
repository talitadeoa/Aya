"""A tela de pendencias e' do NUCLEO (nao do perfil).

O backend sempre foi do motor; a tela tinha ficado no perfil
(``aya_personal/web/backlog.js``). Sem perfil instalado, o card do aside e a
view ``#pendencias`` nao existiam: criar item pelo chat nao mudava nada na
tela. O que este arquivo prova, sem perfil nenhum:

* ``GET /views`` continua vazio (a tela do nucleo nao vem por ali);
* ``GET /static/pendencias.js`` responde 200 como JavaScript (allowlist do
  nucleo, ``aya/serve/web.py::STATIC_ASSETS``);
* o ``index.html`` tem a view ``#view-pendencias`` e o slot do card, e o mapa
  ``TELAS_DO_NUCLEO`` conhece ``#pendencias``;
* o canal ``backlog`` do SSE chama o modulo do nucleo (e nao so' o perfil);
* o realce (``window.Aya.pintarMudancas``) continua exposto e o modulo o chama
  no fim do redesenho — sem isso o item recem-tocado nunca pulsa.

Nada aqui toca rede de verdade: os servidores ouvem em ``127.0.0.1:0``.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from aya.serve import web

RAIZ = Path(__file__).resolve().parent.parent
INDEX = RAIZ / "aya" / "serve" / "static" / "index.html"
MODULO = RAIZ / "aya" / "serve" / "static" / "pendencias.js"


def _html() -> str:
    return INDEX.read_text(encoding="utf-8")


def _modulo() -> str:
    return MODULO.read_text(encoding="utf-8")


# ------------------------------------------------------------- assets ---


def test_pendencias_js_esta_na_allowlist_do_nucleo():
    """O `.js` da tela mora em `static/` e sai por `/static/<nome>`."""
    assert "pendencias.js" in web.STATIC_ASSETS
    achado = web.static_asset("pendencias.js")
    assert achado is not None, "o motor tem de servir o `.js` da propria tela"
    corpo, tipo = achado
    assert corpo == MODULO.read_bytes()
    assert tipo == "text/javascript; charset=utf-8"


def test_modulo_do_nucleo_nao_depende_do_contrato_do_perfil():
    """O nucleo nao injeta contexto (`montar(id, contexto)`) nem tem `botao`."""
    js = _modulo()
    assert "export function montar()" in js
    assert "export function montar(id, contexto)" not in js
    assert "export function render()" in js
    assert "export function card()" in js
    assert "export const estilo" in js
    # O canal do SSE mora no modulo; o `index.html` o chama direto.
    assert "export const evento" in js and "backlog: () =>" in js
    # Sem pill no header (a linha do topo ja estava cheia).
    assert "export const botao" not in js
    # As funcoes do chat vem de `window.Aya` (o modulo roda depois do shared).
    assert "window.Aya" in js
    assert 'api("/pendencias")' in js
    assert 'api("/pendencias/add"' in js
    assert 'api("/pendencias/project"' in js
    assert 'api("/pendencias/done"' in js


def test_css_do_card_usa_o_root_verdadeiro():
    """O root do card e' o `.cartao` (id `pendencias-card`), nao a classe do corpo.

    `cartao()` (shared.js) devolve `div.cartao#pendencias-card` com o corpo
    `.pendencias-card` DENTRO. Regra ".pendencias-card .topo" nunca casa: o
    `.topo` e' filho do `.cartao`. Foi assim que o titulo do card virou
    "Pendênc..." na tela mesmo com o CSS "certo".
    """
    js = _modulo()
    estilo = js[js.index("export const estilo"):]
    # O que estiliza o cabecalho do card tem de ancorar no id/root.
    cabecalho = [linha for linha in estilo.splitlines() if ".topo" in linha]
    assert cabecalho, "o CSS do card perdeu as regras do cabecalho"
    mortas = [linha for linha in cabecalho if re.search(r"(?<!#)\bpendencias-card \.topo", linha)]
    assert mortas == [], (
        "`.pendencias-card .topo` nao casa: o `.topo` e' filho do `.cartao`"
    )
    assert "#pendencias-card .topo" in estilo


def test_o_card_nasce_com_id_e_classe_do_primitivo():
    """O card tem de passar `id` ao `cartao()` (o CSS ancora nele)."""
    js = _modulo()
    trecho = js[js.index("function cardDoAside"):]
    trecho = trecho[: trecho.index("/* ---")] if "/* ---" in trecho else trecho
    assert 'cartao({' in trecho
    assert 'id: "pendencias-card",' in trecho


def test_realce_roda_depois_do_redesenho():
    """O `pintarMudancas` e' chamado NO FIM de `pintar`: antes, nao pinta nada.

    O realce pinta elementos que o redesenho recria; pintar no inicio da
    funcao pegaria os `<li>` que estao sendo descartados (o bug do card que
    so aparecia pulsando no F5).
    """
    js = _modulo()
    assert "window.Aya?.pintarMudancas?.()" in js
    # A chamada fica depois do redesenho do card e da tela.
    corpo = js[js.index("function pintar(dados)") :]
    corpo = corpo[: corpo.index("\n}\n")]
    assert corpo.index("pintarCard();") < corpo.index("pintarTela(estado.dados);")
    assert corpo.index("pintarTela(estado.dados);") < corpo.index("pintarMudancas")


# --------------------------------------------------------------- html ---


def test_index_tem_a_view_e_o_card_das_pendencias():
    texto = _html()
    # A view completa (header.tela + resumo + container).
    assert 'id="view-pendencias"' in texto
    assert 'id="pendencias-tela"' in texto
    assert 'id="pendencias-resumo"' in texto
    # O "x" do canto saiu: fechar e' o "voltar ao chat" do header.
    assert 'id="pendencias-fechar"' not in texto
    # O slot do card no aside fica vazio no HTML (quem desenha e' o modulo).
    assert '<div id="pendencias-card"></div>' in texto
    # O hash e' do nucleo: `telaAtual()` le desse mapa.
    assert '"#pendencias": "pendencias"' in texto
    # `#backlog` era o nome da tela quando ela era do perfil: continua abrindo
    # as pendencias (o backend tambem mantem o alias `/backlog/*`).
    assert '"#backlog": "pendencias"' in texto
    # A barra de telas oferece a tela (celular nao tem aside).
    assert 'id: "pendencias", rotulo: "pendências", hash: "#pendencias"' in texto


def test_index_importa_o_modulo_e_chama_o_canal_backlog():
    texto = _html()
    assert 'await import("/static/pendencias.js")' in texto
    assert "await carregarPendencias()" in texto
    # O card do aside e recarregado junto dos outros.
    assert "moduloPendencias.card()" in texto
    # O canal `backlog` do SSE chega no modulo do NUCLEO...
    assert "moduloPendencias.evento.backlog(evento)" in texto
    # ... e o repasse para as telas do perfil continua (nao removemos o antigo).
    assert 'eventoDaTelaDoPerfil("backlog", evento)' in texto
    # O realce e' exposto no namespace que o modulo le.
    assert "window.Aya.pintarMudancas = pintarMudancas;" in texto
    # A tela acende pelo hash e carrega quando entra.
    assert '$("#view-pendencias").hidden = tela !== "pendencias";' in texto
    assert 'if (tela === "pendencias" && moduloPendencias) moduloPendencias.render();' in texto


def test_o_js_do_nucleo_roda_no_node(tmp_path):
    """O modulo **importa e desenha**, nao so' tem sintaxe valida.

    `node --check` nao pega o que mais quebrava: crase dentro do CSS do
    template literal, funcao declarada duas vezes, id que o `index.html` nao
    cria e o realce pintado antes do redesenho. O harness monta o
    `window.Aya` inteiro (como o navegador faz) e cobre montar -> render ->
    card -> evento do SSE.
    """
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:  # pragma: no cover - ambiente sem Node
        return
    harness = RAIZ / "tests" / "harness_pendencias.mjs"
    resultado = subprocess.run(
        [node, str(harness), str(MODULO)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    saida = resultado.stdout + resultado.stderr
    assert resultado.returncode == 0, saida
    for esperado in (
        "tela desenhada: true",
        "card desenhado: true",
        # O rotulo vem do motor (`label`), nao de uma constante do `.js`.
        'rotulo do motor: "tarefas"',
        # O realce roda DEPOIS do redesenho (bug do card que so pulsava no F5).
        "realce depois do redesenho: realce:depois",
        # N eventos no mesmo turno custam uma requisicao, nao N.
        "SSE + card recarregaram: 1 leitura(s)",
        # O aside e' estreito: o formulario de projeto so' na tela cheia.
        "card sem form de projeto: true",
        "tela ainda tem projeto-acoes: true",
        # O seletor do item e' o nivel de raciocinio, nao o esforco aposentado.
        "seletor de nivel: true | sem esforco: true",
    ):
        assert esperado in saida, f"falta `{esperado}` na saida:\n{saida}"


# ----------------------------------------------------------- servidor ---

def _servidor():
    """Servidor de teste com alvo minimo (nada de motor/rede de verdade)."""
    from aya.interface.remote import RemoteUI
    from aya.serve.server import ServeServer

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

        def run_awaitable(self, aguardavel, timeout=60.0):
            return asyncio.run(aguardavel) if asyncio.iscoroutine(aguardavel) else aguardavel

        def pendencias_snapshot(self) -> dict[str, Any]:
            return {
                "enabled": True,
                "label": "pendências",
                "groups": [],
                "items": [],
                "counts": {"total": 0, "pending": 0},
            }

    servidor = ServeServer(Alvo(), RemoteUI(), host="127.0.0.1", port=0)  # type: ignore[arg-type]
    return servidor


def test_sem_perfil_a_tela_nao_vem_do_views_e_o_asset_responde():
    """Sem perfil: `/views` vazio, `/static/pendencias.js` 200 e `/pendencias` ok."""
    from aya import capabilities
    from tests.http_de_teste import pedir

    assert capabilities.views() == {}
    servidor = _servidor()
    base = servidor.start()
    try:
        resposta = pedir(base, "GET", "/views")
        assert resposta.status == 200
        assert resposta.corpo == {"views": []}

        resposta = pedir(base, "GET", "/static/pendencias.js")
        assert resposta.status == 200
        assert b"export function render()" in resposta.bruto

        resposta = pedir(base, "GET", "/pendencias")
        assert resposta.status == 200
        assert resposta.corpo["label"] == "pendências"
    finally:
        servidor.shutdown()


def test_asset_fora_da_allowlist_continua_404():
    from tests.http_de_teste import pedir

    servidor = _servidor()
    base = servidor.start()
    try:
        assert pedir(base, "GET", "/static/../aya/config.py").status == 404
        assert pedir(base, "GET", "/static/nao-existe.js").status == 404
    finally:
        servidor.shutdown()


# ------------------------------------------------------- o perfil saiu ---


def test_nenhum_markup_antigo_do_perfil_sobrou_no_html():
    """A tela saiu do perfil: os ids antigos (`backlog-*`) nao existem mais."""
    texto = _html()
    assert not re.search(r'id="backlog-', texto)
    assert 'id="view-backlog"' not in texto
