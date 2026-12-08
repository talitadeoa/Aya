# Perfil pessoal — deixar a Aya sua sem fork-ar o repo

A Aya publica é genérica de propósito: ela não conhece schema de banco, rotina,
persona nem vocabulário de ninguém. Tudo que é *de uma pessoa* entra por três
portas, todas sem tocar no código do nucleo:

| Porta | O que guarda | Onde |
|---|---|---|
| `profile.toml` | seções de config que o núcleo não conhece (`[agenda]`, `[estudos]`, `[meu_app]`…) | `~/.config/aya/profile/profile.toml` |
| `[interface]` do TOML/perfil | nome de quem usa, personas em texto, sinônimos falados, contexto do projeto | config |
| pacote Python | o que precisa de código: ferramentas, telas, rotinas, mixins | `AYA_PROFILE` (vazio = sem perfil) |

## 1. `profile.toml` — dados e schemas

```toml
# ~/.config/aya/profile/profile.toml

[agenda]
env_file = "~/agenda/.env"
max_items = 5

[agenda.banco]
tabela_notas = "notes"
tabela_rotinas = "routines"
```

O núcleo **não interpreta** essas seções: elas chegam em `Config.extras` e quem
lê é o pacote/skill que as declarou. Sem `profile.toml`, `extras` fica vazio e
nada muda.

Precedência: **`config.toml` local > `profile.toml` > default do núcleo**, seção
por seção. Assim o arquivo portátil pode ir para um repo privado e o ajuste de
cada máquina continua ganhando.

```bash
aya profile show              # pasta, arquivo, pacote e seções carregadas
aya profile dir               # cria e mostra a pasta do perfil
aya profile export [arquivo]  # grava o perfil portátil (para versionar)
aya profile import arquivo    # traz de outra máquina (faz backup do antigo)
```

## 2. Personas e nome — sem código

```toml
[interface]
user_name = "Ana"
personas = [
  { key = "pesquisadora", name = "Pesquisadora", summary = "pesquisa e escrita",
    directive = "Ajude com pesquisa acadêmica, fichamento e metodologia." },
]
persona_aliases = [{ alias = "academica", key = "pesquisadora" }]
project_context = "Contexto que o agente deve conhecer sobre o meu projeto."
# ou
project_context_file = "~/meu-projeto/CONTEXTO.md"
```

O modo `assistente` é do núcleo; os outros são config. `project_context` entra no
prefixo estável do prompt (cacheável), não no bloco dinâmico.

## 3. O que exige código: `Capability`

Um pacote Python chamado no boot (`Config.load()` → `capabilities.ensure_loaded()`)
registra `Capability(...)` com as partes que dependem de código:

| Campo | Efeito |
|---|---|
| `personas` / `aliases` | modos extras e sinônimos falados |
| `tools` | ferramentas do agente (`build_tools` agrega) |
| `commands` | comandos de barra (`/ajuda` e paleta do web); o corpo é um handler `(motor, argumento)`, não um método de mixin |
| `skills` | descritores do painel |
| `routines` | rotinas contínuas do painel |
| `automations` | agenda declarada (semente da tabela `automations`) |
| `briefing_specs` | conteúdo dos briefings por id de automação (`cfg -> BriefingSpec`); o motor executa reserva, janela, entrega e `record_run` |
| `views` | telas do web do perfil + o `.js` servido em `/static/` (pendências **não** entram: a tela delas é do núcleo) |
| `pending_label` | como a instalação chama a coleção de pendências/tarefas; habilita a ferramenta `anotar_pendencia` (o núcleo só tem o mecanismo) |
| `mixins` | mixins extras do `Orchestrator` (legado: mecanismo deve migrar para o motor; ver `docs/plans/2026-12-07-refatoracao-organizacao.md`) |
| `roles` | frases do bloco "o que está instalado" do prompt |
| `config_models` | schema (`BaseModel`) de cada seção de config do perfil |

`pending_label` é o exemplo do padrão: o núcleo **não** tem coleção de
pendências (agenda/backlog/tarefas são domínio), então ele publica só o
*mecanismo* — a ferramenta `anotar_pendencia`, que chama
`Orchestrator.pending_create(texto, projeto)` e devolve o item gravado. Sem o
campo, a ferramenta não entra no ToolSet (repo genérico, como sempre). Quem
decide se o projeto existe é o perfil: erro de regra volta como `ValueError`
com a lista de projetos, porque quem lê é o modelo.

O pacote do perfil também pode declarar `boot(cfg)`: o núcleo chama depois de
`register()` (via `capabilities.configure(cfg)`, no fim de `Config.load()`).
É ali que o perfil publica os defaults das seções dele em `Config.extras` e
aplica as variáveis `AYA_*` — ver §4.

Regra da seta única: **o núcleo nunca importa o pacote do perfil**; o perfil
importa o núcleo à vontade. Sem o pacote, o app roda genérico — é isso que a
suíte do repo público prova (`tests/test_capabilities.py`).

## 4. Seções de config do perfil

As seções de domínio (`[agenda]`, `[estudos]`, `[briefing]`, `[career]`,
`[backlog]`, `[focus]`, `[x]`) **não** são campos do `Config`: chegam cruas em
`Config.extras`, de onde o pacote do perfil as lê com o próprio modelo
(um leitor como `secao(cfg, "agenda", Modelo)`, que aceita o
dicionario do `extras` e devolve o modelo validado).

```toml
# profile.toml (ou o config.toml local, que ganha seção por seção)
[agenda]
enabled = true
env_file = "~/agenda/.env"
max_items = 5

[backlog]
# Um `.md` por projeto (o nome do arquivo é o projeto). Pode ser pasta,
# arquivo ou glob; uma pasta traz todos os `*.md` dela.
fontes = ["~/backlog"]
workspace = "~/pr-workspace"
# Onde caem os entregáveis de projeto com executor `pasta`
# (vazio = dentro de `workspace`, em `artefatos/`).
artifacts_dir = "~/artefatos"

# Um projeto = tipo + executor. `pr` exige repo; `pasta` exige pasta;
# `manual` só acompanha a lista. Sem executor, ele é derivado.
[[backlog.projetos]]
nome = "aya"
tipo = "codigo"          # codigo | automacao | conteudo | manual
executor = "pr"          # pr | pasta | manual
repo = "seu-usuario/aya"

[[backlog.projetos]]
nome = "animacao"
tipo = "conteudo"
executor = "pasta"
pasta = "~/projetos/animacao"

[[backlog.projetos]]
nome = "ideias"
tipo = "manual"
executor = "manual"

# Mapa legado (ainda vale): projeto -> repositório vira projeto `codigo`/`pr`.
[backlog.repos]
outro = "seu-usuario/outro"
```

O backlog é **arquivo**: `~/backlog/aya.md` com `# aya` e `- item` (ou
`- [x] item`) é o projeto `aya` e a lista dele. Editar o arquivo, escrever
pelo `/backlog add` ou apagar o arquivo muda o card — o banco guarda só o
estado do despacho (fila, PR/entregável). Sem `[backlog] fontes`, só os itens
avulsos do chat aparecem.

O item pode declarar o nível de raciocínio (`[off]`/`[leve]`/`[medio]`/`[alto]`,
baixado como "esforço" até a v14) e carrega um vínculo invisível (`<!-- aya:N -->
`) escrito pela Aya: é ele que mantém o status/PR quando o texto do item for
reescrito. Os níveis são os mesmos de `agent.thinking` e viram
`--thinking <nível>` no `pi` — item sem tag usa o nível do motor. O parágrafo
antes da lista é a descrição do projeto (vai para o prompt do pi). Tudo isso é
editável pelo próprio card do backlog, que grava este bloco TOML por você.

Regras:

- **default é do perfil**: no boot ele publica o modelo completo em `extras`,
  então seção ausente vale o default (e não "desligado"). Sem pacote, `extras`
  fica vazio e nada de domínio existe;
- **ambiente vence**: as variáveis `AYA_*` do domínio continuam valendo e são
  aplicadas pelo perfil depois do TOML (um `ENV_MAP` proprio, aplicado
  no `boot(cfg)`).
  Precedência: ambiente/`.env` > TOML > default;
- **o painel não perde a edição**: o perfil publica o schema em
  `capabilities.config_models()` e `control/settings.py` usa esse schema para
  editar o TOML com validação de tipo e faixa.

Variáveis de ambiente do domínio (todas opcionais):

| Seção | Variáveis |
|---|---|
| `agenda` | `AYA_AGENDA_ENABLED`, `_ENV_FILE`, `_MAX_ITEMS`, `_NOTIFY_PENDING`, `_POLL_MINUTES`, `_TASKS_POLL_SECONDS` |
| `estudos` | `AYA_ESTUDOS_ENABLED`, `_ENV_FILE`, `_POLL_MINUTES`, `_REMIND_WHEN_LATE`, `_REMIND_AT`, `_MAX_ITEMS` |
| `briefing` | `AYA_BRIEFING_ENABLED`, `_MORNING_AT`, `_NOON_AT`, `_NOON_UNTIL`, `_MORNING_ROUTINE`, `_MAX_TASKS`, `_EVENING_ENABLED`, `_EVENING_AT`, `_EVENING_UNTIL`, `_EVENING_INSIGHT`, `_MARKET_ENABLED`, `_MARKET_AT`, `_MARKET_UNTIL` |
| `career` | `AYA_CAREER_ENABLED`, `_AT`, `_UNTIL`, `_MAX_ITEMS`, `_STATE_FILE` |
| `backlog` | `AYA_BACKLOG_ENABLED`, `_WORKSPACE`, `_ARTIFACTS_DIR`, `_GITHUB_OWNER`, `_BASE_BRANCH`, `_PRUNE_DAYS` |
| `focus` | `AYA_FOCUS_ENABLED`, `_PATH`, `_PROMPT_ON_MOON` |
| `x` | `AYA_X_ENABLED`, `_SECRETS_DIR` |

Os dados pessoais (cargos, cidade, piso salarial, dono do GitHub) **não** viram
variável de ambiente: lista não escala em `KEY=VALUE`, e o `profile.toml` é o
lugar deles.

## O que o núcleo NÃO faz sem perfil

- Agenda, backlog, estudos, vagas, carteira de ativos, X, focos/fases da lua.
- Briefing de manhã/meio-dia/noite montado sobre esses dados.
- Comandos `/bolsa`, `/carteira`, `/metas`, `/painel`, `/foco`, `/tarefas`,
  `/backlog`.
- Telas `#backlog` e afins (a de **pendências**, `#pendencias`, é do núcleo:
  card no aside, tela cheia e tempo real funcionam sem perfil nenhum).
- Personas acadêmica/profissional/investidora.

Se você usava tudo isso, o pacote pessoal é o que devolve — nada foi perdido,
só passou a ser instalação.
