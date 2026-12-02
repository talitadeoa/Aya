# Perfil pessoal — deixar a Gaia sua sem fork-ar o repo

A Gaia publica é genérica de propósito: ela não conhece schema de banco, rotina,
persona nem vocabulário de ninguém. Tudo que é *de uma pessoa* entra por três
portas, todas sem tocar no código do nucleo:

| Porta | O que guarda | Onde |
|---|---|---|
| `profile.toml` | seções de config que o núcleo não conhece (`[agenda]`, `[estudos]`, `[meu_app]`…) | `~/.config/gaia/profile/profile.toml` |
| `[interface]` do TOML/perfil | nome de quem usa, personas em texto, sinônimos falados, contexto do projeto | config |
| pacote Python | o que precisa de código: ferramentas, telas, rotinas, mixins | `GAIA_PROFILE` (vazio = sem perfil) |

## 1. `profile.toml` — dados e schemas

```toml
# ~/.config/gaia/profile/profile.toml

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
gaia profile show              # pasta, arquivo, pacote e seções carregadas
gaia profile dir               # cria e mostra a pasta do perfil
gaia profile export [arquivo]  # grava o perfil portátil (para versionar)
gaia profile import arquivo    # traz de outra máquina (faz backup do antigo)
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
| `commands` | comandos de barra (`/ajuda` e paleta do web) |
| `skills` | descritores do painel |
| `routines` | rotinas contínuas do painel |
| `automations` | agenda declarada (semente da tabela `automations`) |
| `views` | telas do web + o `.js` servido em `/static/` |
| `mixins` | mixins extras do `Orchestrator` |
| `roles` | frases do bloco "o que está instalado" do prompt |
| `config_models` | schema (`BaseModel`) de cada seção de config do perfil |

O pacote do perfil também pode declarar `boot(cfg)`: o núcleo chama depois de
`register()` (via `capabilities.configure(cfg)`, no fim de `Config.load()`).
É ali que o perfil publica os defaults das seções dele em `Config.extras` e
aplica as variáveis `GAIA_*` — ver §4.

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

[backlog.repos]
gaia = "seu-usuario/gaia"
```

O backlog é **arquivo**: `~/backlog/gaia.md` com `# gaia` e `- item` (ou
`- [x] item`) é o projeto `gaia` e a lista dele. Editar o arquivo, escrever
pelo `/backlog add` ou apagar o arquivo muda o card — o banco guarda só o
estado do despacho (fila, PR). Sem `[backlog] fontes`, só os itens avulsos do
chat aparecem.

Regras:

- **default é do perfil**: no boot ele publica o modelo completo em `extras`,
  então seção ausente vale o default (e não "desligado"). Sem pacote, `extras`
  fica vazio e nada de domínio existe;
- **ambiente vence**: as variáveis `GAIA_*` do domínio continuam valendo e são
  aplicadas pelo perfil depois do TOML (um `ENV_MAP` proprio, aplicado
  no `boot(cfg)`).
  Precedência: ambiente/`.env` > TOML > default;
- **o painel não perde a edição**: o perfil publica o schema em
  `capabilities.config_models()` e `control/settings.py` usa esse schema para
  editar o TOML com validação de tipo e faixa.

Variáveis de ambiente do domínio (todas opcionais):

| Seção | Variáveis |
|---|---|
| `agenda` | `GAIA_AGENDA_ENABLED`, `_ENV_FILE`, `_MAX_ITEMS`, `_NOTIFY_PENDING`, `_POLL_MINUTES`, `_TASKS_POLL_SECONDS` |
| `estudos` | `GAIA_ESTUDOS_ENABLED`, `_ENV_FILE`, `_POLL_MINUTES`, `_REMIND_WHEN_LATE`, `_REMIND_AT`, `_MAX_ITEMS` |
| `briefing` | `GAIA_BRIEFING_ENABLED`, `_MORNING_AT`, `_NOON_AT`, `_NOON_UNTIL`, `_MORNING_ROUTINE`, `_MAX_TASKS`, `_EVENING_ENABLED`, `_EVENING_AT`, `_EVENING_UNTIL`, `_EVENING_INSIGHT`, `_MARKET_ENABLED`, `_MARKET_AT`, `_MARKET_UNTIL` |
| `career` | `GAIA_CAREER_ENABLED`, `_AT`, `_UNTIL`, `_MAX_ITEMS`, `_STATE_FILE` |
| `backlog` | `GAIA_BACKLOG_ENABLED`, `_WORKSPACE`, `_GITHUB_OWNER`, `_BASE_BRANCH`, `_PRUNE_DAYS` |
| `focus` | `GAIA_FOCUS_ENABLED`, `_PATH`, `_PROMPT_ON_MOON` |
| `x` | `GAIA_X_ENABLED`, `_SECRETS_DIR` |

Os dados pessoais (cargos, cidade, piso salarial, dono do GitHub) **não** viram
variável de ambiente: lista não escala em `KEY=VALUE`, e o `profile.toml` é o
lugar deles.

## O que o núcleo NÃO faz sem perfil

- Agenda, backlog, estudos, vagas, carteira de ativos, X, focos/fases da lua.
- Briefing de manhã/meio-dia/noite montado sobre esses dados.
- Comandos `/bolsa`, `/carteira`, `/metas`, `/painel`, `/foco`, `/tarefas`,
  `/backlog`.
- Telas `#backlog` e afins.
- Personas acadêmica/profissional/investidora.

Se você usava tudo isso, o pacote pessoal é o que devolve — nada foi perdido,
só passou a ser instalação.
