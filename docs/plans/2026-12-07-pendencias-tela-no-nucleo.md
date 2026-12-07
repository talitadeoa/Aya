# Tarefa: mover a tela de Pendências do perfil para o núcleo

> **Feito (2026-12-07).** Aplicado contra `d9b9c02` no repo `Aya` e `2697722`
> no repo `aya-perfil`. O código venceu o plano em dois pontos, e a doc já
> conta isso: (1) o `.js` virou `aya/serve/static/pendencias.js` com
> `montar()` sem argumentos (lê `window.Aya`/`window.Aya.tela`) e ids
> `pendencias-*` — sem ``pendencias.js`` na allowlist da tela de perfil; (2) a
> recarga do card passou a ter trava (`estado.recarga`): N eventos `backlog` no
> mesmo turno custam uma requisição. Testes: `tests/test_pendencias_tela_nucleo.py`
> + `tests/harness_pendencias.mjs` (Node, DOM falso) e
> `tests/test_serve_web.py` no repo do perfil.

## O problema

Pendências **são do núcleo** — o backend está lá há tempos:

- `aya/pendencias/` (serviço, fachada, worker, despacho ao `pi`)
- `aya/controller/pendencias.py` (`PendenciasService`)
- `aya/serve/rotas/pendencias.py` (`/pendencias/*`, alias `/backlog/*`)
- tabela `pending_items` no schema v14
- ferramenta `anotar_pendencia`

Mas **a tela ficou no perfil**: `aya_personal/web/backlog.js` (1008 linhas),
publicada por `Capability.views` em `aya_perfil/aya_personal/__init__.py`.

**Consequência:** com um perfil instalado que não declare essa tela — ou sem
perfil nenhum — o card do aside e a tela `#backlog` **não existem**. O backend
funciona, as rotas respondem, a ferramenta cria item, e a pessoa não vê nada
mudar. Isso contradiz o `AGENTS.md`:

> Pendências são do núcleo, de propósito. Projetos e tarefas todo mundo tem.
> `aya/pendencias/` é o pacote… O que é de perfil é o **vocabulário**
> (`Capability.pending_label`) e a persona — nada do backend.

E o invariante da seta única (verificado por `scripts/checar_camadas.py` e
`tests/test_camadas.py`) é sobre *imports*: a tela do perfil não viola a regra
tecnicamente, mas viola o **espírito** — pendência sem perfil não tem UI.

## Objetivo

A tela de Pendências passa a ser do núcleo. O perfil deixa de declará-la e fica
só com o vocabulário (`Capability.pending_label = "pendências"`).

Estado final esperado:

1. **Sem perfil instalado**, `#pendencias` funciona: card no aside, tela cheia,
   adicionar/concluir/apagar item, criar/apagar/renomear projeto, tempo real.
2. `aya_personal/web/backlog.js` **não existe mais**.
3. `GET /views` do perfil não devolve mais a tela `backlog`.
4. Rótulo "Pendências" vem do núcleo; o perfil continua podendo trocar por
   `Capability.pending_label` (ex.: "tarefas") — mas **não pode mais quebrar a
   tela** se mudar o rótulo.

## Antes de editar (leitura obrigatória)

- `AGENTS.md` — invariantes, receita "Nova tela do web", armadilhas.
- `aya/serve/static/index.html` — `carregarTelas`, `contextoDoPerfil`,
  `pintarTelaAtual`, `pintarTelas`, `marcarMudanca`/`pintarMudancas`,
  `case "backlog"`.
- `aya/serve/web.py` — `STATIC_ASSETS` (allowlist) e `views()`.
- `aya/serve/rotas/nucleo.py` — `_asset()` (núcleo + fallback do perfil).
- `aya/capabilities.py` — `views()`.
- `aya_personal/web/backlog.js` — o módulo a migrar (inteiro).
- `aya_personal/__init__.py` — `VIEWS`.
- `tests/com_perfil/` e `tests/conftest.py` — a fixture `sem_perfil_instalado`.

> Nota: `TELAS_DO_NUCLEO` fica perto da linha 1076 de `index.html`;
> `pintarTelaAtual` logo depois. Leia as duas antes de mexer.

## Plano

### 1. Mover o arquivo

`aya_personal/web/backlog.js` → `aya/serve/static/pendencias.js`.

Manter o conteúdo; mudar o que depende do contrato de tela do perfil:

- `export function montar(id, contexto)` **deixa de existir**: o núcleo não é
  importado por `import()` dinâmico com contexto injetado.
- As funções que hoje recebem tudo por injeção (`api`, `el`, `texto`, `aviso`,
  `tratar401`, `irParaTela`, `voltarAoChat`, `cartao`, `seta`) passam a usar
  `window.Aya.*` (já disponível — o módulo roda depois de `shared.js`).
- `$`, `porId`, `estado` viram módulo-level (`const`) em vez de `let` preenchido
  em `montar`.
- `export const estilo` continua: o núcleo injeta o CSS da tela no boot
  (ver passo 3), como o perfil fazia com `injetarEstilo`.
- `export const evento = { backlog: ... }` vira uma tabela que o núcleo registra
  em `eventosDoNucleo` (ver passo 4).

### 2. Registro do asset

`aya/serve/web.py`: acrescentar `"pendencias.js"` a `STATIC_ASSETS` (é a
allowlist do núcleo; o arquivo agora mora em `aya/serve/static/`).

### 3. A tela no `index.html`

- `<section id="view-pendencias" hidden aria-label="Pendências">` ao lado de
  `#view-automacoes` — com `<header class="tela">` (título, resumo, "voltar",
  "atualizar") e dois containers: `#pendencias-tela` (a tela cheia) e
  `#pendencias-card` (o aside). O botão `×` de fechar, que existia no plano
  inicial, saiu: fechar é o "voltar ao chat" do header.
- O slot do card no aside: `<div id="pendencias-card"></div>` em `<aside>`,
  **antes** de `#view-slots` (o card de pendências é do núcleo; os do perfil
  continuam em `#view-slots`).
- `<script type="module" src="/static/pendencias.js">`? **Não** — o padrão do
  repo é script clássico + `<script>` inline. Importar dinamicamente é o que o
  perfil fazia; o núcleo pode usar
  `import("/static/pendencias.js").then(...)` dentro de `carregarTelas()` (ou
  de uma `carregarPendencias()` própria) e guardar o módulo numa variável.
- Atualizar `pintarTelaAtual()`: `#view-pendencias` acende quando
  `telaAtual() === "pendencias"`; `#pendencias-card` some junto do card de
  automações quando a tela cheia abre (o aside não aparece em `mostra tela`).
- `TELAS_DO_NUCLEO` (hoje `{ "#automacoes": "automacoes" }`) ganha
  `"#pendencias": "pendencias"` — `telaAtual()` já lê desse mapa, então não
  precisa de `if` novo.
- `pintarTelas()`: acrescentar `{ id: "pendencias", rotulo: "pendências",
  hash: "#pendencias" }` à lista `itens`, depois de automações (as telas do
  perfil entram no laço seguinte; pendências não passa mais por lá).
- `pintarTelaAtual()`: `$("#view-pendencias").hidden = tela !== "pendencias"`,
  no mesmo estilo do `#view-automacoes`, e a chamada de carga
  (`if (tela === "pendencias") carregarPendencias()`).

### 4. Eventos SSE

Hoje o `case "backlog"` chama `eventoDaTelaDoPerfil("backlog", evento)`.
Como a tela agora é do núcleo, chamar **direto** o módulo:

```js
case "backlog":
  if (evento.id) marcarMudanca(evento.id);
  if (evento.project) marcarMudancaProjeto(evento.project);
  moduloPendencias?.evento?.backlog?.(evento);
  break;
```

Manter o `eventoDaTelaDoPerfil` para as telas do perfil continuarem
funcionando (não remover).

**O realce só funciona se o módulo chamar `window.Aya.pintarMudancas()` no fim
do seu redesenho** (foi o bug corrigido em `d9b9c02`). O `marcarMudanca` /
`pintarMudancas` do `index.html` já está correto — apenas garantir que
`window.Aya.pintarMudancas` continue sendo exposto e que o `pintarBacklog`
migrado chame no fim.

### 5. Band-aid no perfil

`aya_perfil/aya_personal/__init__.py`: remover a entrada `backlog` de `VIEWS`
(deixar `{"dir": str(WEB_DIR), "views": []}` ou simplesmente `VIEWS = {}` se
nada mais usa). **Não apagar o diretório `web/`** — pode ter outros arquivos.
Apagar `aya_personal/web/backlog.js` depois de migrar.

Manter `Capability.pending_label = "pendências"`.

### 6. Testes

Novos, em `tests/`:

- `test_pendencias_tela_nucleo.py`:
  - sem perfil (`sem_perfil_instalado`), `GET /views` **não** tem `backlog`;
  - `GET /static/pendencias.js` responde 200 e `Content-Type` JS;
  - `GET /pendencias` continua respondendo (já coberto por
    `test_pendencias_motor.py`, mas confirme no mesmo teste);
  - `pintarMudancas` exposto: teste de fumaça do HTML (o `index.html` contém
    `window.Aya.pintarMudancas` e o `case "backlog"` chama o módulo).
- Ajustar `tests/test_camadas.py` se ele checar arquivos do perfil por nome.
- Rodar `tests/com_perfil/` (não deve quebrar: a tela saiu do perfil).

### 7. Doc

- `AGENTS.md`: atualizar a linha do mapa de código (tela de pendências agora no
  núcleo) e a receita "Nova tela do web" (o núcleo tem `#view-pendencias`;
  acrescentar que pendências é o exemplo de tela **do núcleo**, não de perfil).
- `docs/README.md`: nada a acrescentar (não é doc nova), mas conferir se algum
  link aponta para `aya_personal/web/backlog.js`.

## Regras de escopo

1. **Não commitar sem o usuário pedir.** Deixar o diff para revisão.
2. Comentários em português, sem acento ("sessao", "execucao"). UI em pt-BR.
3. Não introduzir dependência nova. Sem build, sem framework — o web é
   `index.html` + CSS + JS clássicos.
4. **Não** mexer no backend de pendências (`aya/pendencias/`,
   `aya/controller/pendencias.py`, rotas) — ele já está certo. Esta tarefa é
   só a **tela**.
5. Verificação no fim, **uma vez**:
   `.venv/bin/python -m pytest -q && .venv/bin/ruff check aya tests && .venv/bin/mypy`
   Mais, no repo do perfil: o import do módulo (`node --input-type=module -e
   "import('./aya_personal/web/backlog.js')"` deixa de existir; o equivalente é
   `node --check aya/serve/static/pendencias.js` **não** funciona para ESM —
   use um import dinâmico contra o arquivo novo, ou apenas confie no teste HTTP
   que baixa o arquivo).

## Armadilhas conhecidas (não repita)

- **`pintarMudancas` antes do redesenho = realce invisível.** O card redesenha
  com `fetch`; pintar num `setTimeout(0)` pega o DOM velho. Chame no fim do
  `pintarBacklog`, com a fila do `index.html` preservando o que não foi pintado.
- **`ids.clear()` incondicional engolia a fila** no primeiro passe. Correção já
  aplicada em `d9b9c02` — não reintroduza.
- **`backlogAbertura.card: false`** fazia o card nascer recolhido, contra o
  próprio comentário. Já corrigido para `true`.
- **`_ID_RE` do `markdown.py`** aceita `<!-- aya:N -->` e `[id:N]`. Comparar só
  com `[id:N]` (como o código fazia) deixava de achar o item que a própria Aya
  escreveu. Corrigido; use `_id_da_linha`.
- **Item apagado sai do `.md` antes do banco**, senão o próximo sync o traz de
  volta com id novo.
- **O `sync` adota o item de chat** que a própria Aya escreveu no `.md`
  (`_adotar_previsto`); sem isso o card mostra o mesmo item duas vezes.
- **`window.Aya` mora em `shared.js`**, mas `pintarMudancas` mora no
  `index.html`. O `index.html` é quem acrescenta a função ao namespace
  (`window.Aya.pintarMudancas = pintarMudancas`), porque roda depois do
  `shared.js`.
- **`aya serve` roda CSS/JS do disco a cada request**, mas o navegador cacheia:
  testar com hard reload. E o processo precisa de restart para pegar
  `web.py`/`STATIC_ASSETS`.

## Critério de pronto

- Sem perfil: `aya serve`, abrir `/`, card "Pendências" aparece no aside,
  adicionar item pelo chat muda a tela na hora.
- `GET /views` sem perfil devolve `{"views": []}`.
- `GET /static/pendencias.js` → 200.
- `pytest`, `ruff`, `mypy` verdes.
- `aya_personal/web/backlog.js` removido; `VIEWS` do perfil sem `backlog`.
