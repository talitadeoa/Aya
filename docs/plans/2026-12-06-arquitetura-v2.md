# Aya v2 — contrato de perfil e refatoração do motor

> **Decisão que este documento toma:** não reescrever o motor. O problema não é
> o tamanho de `aya/` nem a qualidade do código — é **como o perfil entra nele**.
> Hoje são três mecanismos diferentes, nenhum versionado. A v2 troca os três por
> um só: um contrato de perfil explícito, com manifesto, versão e verificação.
>
> Medido em 2026-12-06, `main` = `12b14a6`, árvore de trabalho com o router
> ainda não commitado.

---

## 1. Diagnóstico medido

### 1.1 Onde o código está

| Repo | `aya/` | perfil | testes | estado |
|---|---|---|---|---|
| `talitadeoa/Aya` (público) | 35.696 linhas | — (só fixtures) | 18.496 linhas / 996 testes | vivo |
| `Aya-pessoal` (privado) | **33.373 (espelho, congelado em 01/12)** | 10.159 | 10.488 | divergiu — é o E1 |

> Números medidos em 2026-12-06, depois do merge `merge-poda`. O espelho do
> privado está **atrás** do público (não tem `pending_label`, `Capability.routes`,
> `set_canal`, `pendencias.py` nem o router ligado) — não há nada a resgatar
> dele, só a deletar. Ver §4.

Distribuição do público:

| Módulo | Linhas | Veredito para a v2 |
|---|---|---|
| `controller/` | 6.701 | **refatorar** (F4/F6 do `docs/refatoracao.md`) |
| `serve/` | 5.675 | refatorar (F1/F2/F3) |
| `agent/` | 4.528 | manter |
| `control/` | 3.825 | manter, tirar citações de domínio |
| `interface/` | 3.378 | manter (F6.4 é opcional) |
| raiz `aya/*.py` | 2.049 | manter |
| `memory/` | 1.870 | tirar migrações do perfil (F5.3) |
| `config/` | 1.702 | **reescrever o `extras`** (§4.4) |
| `secondbrain/` | 1.234 | manter |
| `telegram/` `audiobook/` `audio/` `skills/` `pi/` `client/` `whatsapp/` `stt/` `tts/` `browser/` | 4.971 | manter |

**~19.600 linhas são integração chata e verificada** (transporte, provedores,
schema, hardware, APIs externas). Nenhuma reescrita por prompt melhor devolve
isso mais barato do que ele já custou.

### 1.2 As três portas de acoplamento (a causa raiz)

| Porta | Como funciona hoje | Por que apodrece |
|---|---|---|
| `aya/capabilities.py` | dataclass `Capability` com **18 campos** `Any`, 15 funções de consulta, 15 pontos de chamada no núcleo | campo novo = linha nova em 2 lugares; sem versão; sem validação |
| `Capability.mixins` | mixins do perfil são **compostos na classe** `Orchestrator` por MRO (`orchestrator_base`) | o núcleo chama `self.start_backlog()`, `self._show_dashboard()`, `self._handle_quote` por atributo — acoplamento total disfarçado de plugin. `controller/contract.py` tem 401 linhas e 52 `@abstractmethod` porque disto |
| `Config.extras` + `secao()` | seções de domínio entram cruas num `dict`; o perfil adivinha o tipo a cada leitura (objeto → dict → default) | sem schema validado no núcleo, sem erro na hora certa, sem `doctor` |

Nenhuma das três tem: versão de contrato, manifesto, verificação na instalação,
ou namespace de banco. É por isso que o espelho existiu — sem contrato estável, a
única forma de o perfil acompanhar o motor era copiar o motor.

### 1.3 Estado da árvore

- **E0 concluído.** `aya/serve/rotas/` (6 arquivos) + `aya/serve/target.py`
  estão commitados; `server.py` chama `rotas_mod.despachar` (GET e POST);
  `Capability.routes` existe e `tests/com_perfil/` passa.
- Fica de fora do E0, de propósito: o job `perfil` no CI (é o E9) e a cobertura
  do `baseline-tamanho.toml` para `do_POST` (dívida de forma, não de contrato).

> Os números desta seção na versão original ("untracked", "15 testes
> vermelhos", 140/343 linhas) descreviam a árvore de 2026-12-06 antes do E0 e
> ficaram como exemplo de número à mão envelhecendo: o commit `merge-poda`
> fechou o merge e o E0 junto.

---

## 2. Custo das duas rotas

| | Reescrever do zero | Consertar + v2 |
|---|---|---|
| Volume a produzir | ~35.000 linhas, das quais ~19.600 são integração | ~6.000 linhas movidas/alteradas |
| Testes | as ~18.500 linhas de teste a reescrever (ou descobrir de novo os mesmos bugs) | mantém os existentes como rede |
| Perfil durante a obra | roda no motor velho → **dois motores** | roda no motor vivo, com migração em paralelo |
| Risco | parity em 70% é fácil, os 30% finais (cookie/nonce/SSE/permissão/áudio) custam meses | cada etapa é PR pequeno com volta atrás |
| Ganho no fim | código mais bonito | contrato que impede o acoplamento voltar |
| Verdicto | **não** | **sim** |

Reescrever só se justifica se a intenção fosse **mudar o produto** (outra
linguagem, multiusuário, sem TUI, sem áudio local). Não é o caso: o produto está
certo; o encaixe do perfil é que não está.

---

## 3. Arquitetura v2 — o contrato de perfil

### 3.1 Princípio único

> **O motor não conhece o perfil. O perfil não toca no motor: ele implementa um
> contrato versionado e recebe uma API estreita.**

Hoje o perfil recebe `motor` inteiro (via `self` do mixin). Na v2 ele recebe
`api`: um objeto de ~10 métodos, sem estado interno do orquestrador.

### 3.2 Manifesto — o perfil se declara em dados

`profile.toml` (na pasta do perfil, `~/.config/aya/profile/`) ganha cebeçalho
obrigatório:

```toml
[aya]
protocol = 2                  # contrato que este perfil implementa
package = "aya_personal"      # entry point "aya.profiles" declarado no pyproject
name = "perfil pessoal da Talita"

[aya.requires]
aya = ">=2.0,<3"              # faixa de motor aceita

[[aya.capacidades]]           # o que o perfil promete entregar (verificável)
id = "agenda"
roles = ["agenda.enabled"]
```

Regras:

- `protocol` é comparado com `aya.profile_sdk.PROTOCOL`. Divergiu → **boot
  recusa** com mensagem de ação (`aya profile check` mostra a matriz).
- `aya.requires` é checado contra `aya.__version__` na instalação e no boot.
- Declarar em dados não é burocracia: é o que permite `doctor`, matriz de CI e
  mensagem de erro boa em vez de `AttributeError` no meio de um turno.

### 3.3 Descoberta — entry point, não `importlib` por nome

```toml
# pyproject.toml do aya-personal
[project.entry-points."aya.profiles"]
pessoal = "aya_personal:perfil"
```

- `uv pip install` basta. Some `AYA_PROFILE=modulo.qualquer`, some
  `aya-profile-shim` (symlink + dist-info falsa para driblar o editable), some o
  `sys.path` acidental.
- `AYA_PROFILE` continua existindo **só como override** (`""` = núcleo puro),
  que é o que os testes do público já usam.

### 3.4 `perfil.py` — a superfície do perfil

```python
# aya_personal/__init__.py (vira ~80 linhas, era 116 + 7 mixins de 1.487)
from aya.profile_sdk import Perfil, api


def perfil(a: api.ProfileAPI) -> Perfil:
    return Perfil(
        capacidades=[
            a.capacidade(
                id="agenda",
                config=AgendaConfig,           # seção tipada (era extras + secao())
                servicos={"agenda": AgendaService},   # instanciados pelo núcleo
                ferramentas=agenda_tools,      # fábrica (tool_ctx) -> [Tool]
                automacoes=agenda_automacoes,  # (cfg) -> [Automation]
                rotinas=AGENDA_ROTINAS,        # declarativas (id, gate, clock)
                roles={"agenda.enabled": "agenda do dia"},
            ),
            a.capacidade(id="backlog", servicos={"backlog": BacklogService},
                         rotas=BACKLOG_ROTAS, banco=BACKLOG_MIGRACOES,
                         telas=[Tela("backlog", "#backlog", "Backlog", "backlog.js")],
                         comandos=[CMD_BACKLOG]),
            # career, briefing, finance, estudos, x, tasks...
        ],
        ganchos=Ganchos(           # 5 métodos no máximo, todos tipados
            ao_subir=...,          #  era _start_profile_workers/_start_backlog
            ao_descer=...,         #  era _stop_profile_workers
            ao_automatizar=...,    #  era _automation_briefing/_automation_career
            painel=...,            #  era Capability.dashboard
        ),
    )
```

O que **sai**:

| Hoje | v2 |
|---|---|
| `Capability` com 18 campos `Any` | `Perfil` com `capacidade(...)` validada por `Protocol` |
| `Capability.mixins` + MRO no `Orchestrator` | `servicos` no registry + 5 `ganchos` |
| `PersonalContract` (129 linhas, ~20 `@abstractmethod`) | deletado: `api` é o contrato |
| `motor._show_dashboard()`, `motor.start_backlog()` | `api.painel()` / `api.servico("backlog").start()` chamados pelo perfil |
| `handler(motor, argumento)` | `handler(ctx: PerfilCtx, argumento)` — `ctx.servico("carteira")` |
| `Config.extras` + `secao()` adivinhando tipo | `capacidade.config` → `cfg.secao("agenda") -> AgendaConfig` validada |
| `_automation_briefing`, `_automation_career`, `_automation_market` | handlers registrados por id, sem `elif` no agendador |

### 3.5 Banco — namespace do perfil

O público ainda tem `backlog_items` e as migrações v8/v10/v13 em
`memory/store.py`. Na v2:

```python
# o núcleo entrega, o perfil é dono do próprio schema
def migrar(self, banco: api.Banco) -> None:
    banco.aplicar(1, self._criar_backlog)      # roda uma vez, versionado
```

- Perfil usa **arquivo próprio** (`aya_personal.db`) por padrão, na mesma pasta
  de dados; `[aya.banco] arquivo = "compartilhado"` é opt-in, com tabelas
  prefixadas `p_<id>_*`.
- `memory/store.py` volta a ter só o schema do núcleo (conversations, turns,
  records, meta, reminders, runs, automations, routines).
- Ganho colateral: perfil pode evoluir schema sem tocar em `SCHEMA_VERSION` do
  motor, que é a razão nº 1 de PR travado entre os dois repos.

### 3.6 Rotas e telas

Já desenhado no `docs/refatoracao.md` F2.1/F2.2 e **metade feito** (o router
existe, desconectado):

- `api.rota("GET", "/backlog", handler)` → o núcleo registra no router e é dono
  da autenticação (`Acesso.CHAT`/`PAINEL`). O perfil nunca lê token.
- `api.tela(...)` → `GET /views` + allowlist de `.js` (isto já funciona hoje).
- Sem perfil: 404 de verdade. Não 503 `backlog_unavailable` — esse código existe
  só porque o domínio mora no núcleo.

### 3.7 Ciclo de vida e diagnóstico

```
aya boot ──▶ descobre entry points ──▶ checa protocol/versão ──▶ cria API
        ──▶ valida manifest + config tipada ──▶ migra banco do perfil
        ──▶ registra rotas/telas/comandos/tools/automações ──▶ ao_subir()
```

`aya profile check` (novo) responde, sem subir o motor:

```
perfil: pessoal  protocol 2  (motor: 2.0.0, exige >=2.0,<3)  OK
capacidades: agenda, backlog, career, briefing, finance, estudos, x, tasks
config: [agenda] OK, [backlog] OK, [career] AVISO: enabled sem state_file
banco: aya_personal.db schema 3 (migrações pendentes: 0)
rotas: 11 | telas: 1 | comandos: 7 | ferramentas: 5 | automações: 4
```

É o que falta hoje para "exportável e configurável" ser verificável em vez de
esperança.

---

## 4. Repositórios e empacotamento (aí sim: dois repos claros)

| Repo | Papel | Conteúdo |
|---|---|---|
| `talitadeoa/aya` (público) | motor | `aya/`, `tests/`, `docs/`, `aya/profile_sdk/` |
| `talitadeoa/aya-personal` (privado) | **perfil** | `aya_personal/`, `profile.toml`, `tests/` do domínio, `scripts/` |
| `aya-profile-template` (público, novo) | molde | perfil mínimo de exemplo (1 capacidade, 1 rota, 1 tela) |

Regras:

- `aya-personal/pyproject.toml` declara `dependencies = ["aya-assistant>=2,<3"]`
  e **não tem `aya/` dentro**. Fim do espelho, fim do shim.
- Um só venv por máquina: `uv pip install -e ../Aya` + `uv pip install -e .` no
  perfil.
- `scripts/publico.py` e `scripts/espelho.py` morrem na E1: não há mais o que
  exportar.
- Dados pessoais (`profile.toml`, `aya_personal.db`, `.env`) fora de qualquer
  repo, por padrão em `~/.config/aya/profile/` e `~/.local/share/aya/`.

---

## 5. Etapas

Cada etapa é um PR com suíte verde na entrada e na saída. Ordem obrigatória:
E0 → E1 → E2 → (E3 ∥ E4) → E5 → E6 → E7 → E8 → E9.

### E0 — Fechar a árvore ✅ **concluído** (`merge-poda`)

1. ~~Rodar o F1 até o fim~~ **feito**: `server.py` chama `rotas.despachar` nos
   dois verbos; o router está commitado (6 arquivos) e `legado` (backlog) entrou
   como tabela de rotas. `do_GET`/`do_POST` ainda não têm ~30 linhas — ficou como
   dívida de forma (F6), não de contrato.
2. ~~`routes: tuple[Any, ...]` em `Capability` + `rotas.registrar`~~ **feito**.
3. ~~`test_camadas`~~ **feito**.
4. **Pendente:** job `perfil` no CI. É item do E9, não bloqueia mais nada.

**Desvio registrado do aceite:** `pytest/ruff/mypy` verdes e router ligado — sim;
job `perfil` no CI — não. E2–E6 não constroem sobre areia: os 996 testes do
motor passam e `tests/com_perfil/` existe.

### E1 — Matar o espelho (F7)

1. Remover `Aya-pessoal/aya/` inteiro; `pyproject` do perfil passa a depender de
   `aya-assistant`; `Abrir Aya.command` instala o motor do público.
2. Mover para o público o que era código de motor que só existia lá (se algo
   divergiu de verdade: `capabilities.py`/`profile.py`/`store.py`/`app.py` —
   diff de 4 arquivos, já identificado).
3. Deletar `scripts/publico.py`, `scripts/espelho.py`, `scripts/publico/`.
4. Aposentar o `aya-profile-shim`.

**Aceite:** `Aya-pessoal/aya/` não existe; `python -c "import aya, aya_personal"`
resolve um motor e um perfil; suíte do perfil verde.

> **Medido antes de fazer:** com só `aya_personal/` + `tests/` copiados para
> fora do repo privado e o motor do público no `PYTHONPATH`, a suíte do perfil
> dá **587 passed** e `ruff`/`mypy` verdes em `aya_personal`. As 31 falhas que
> aparecem são de dois testes que leem `Path(__file__).parent.parent / "aya"`
> (`test_serve_web.py`, `test_routines_gate.py`) — ou seja, assumem o espelho.
> Corrigir o caminho para `Path(aya.__file__).parent` é o único trabalho de
> código do E1 além do `pyproject`.

### E2 — Contrato: manifesto, protocolo, entry point

1. Novo pacote `aya/profile_sdk/` (~250 linhas): `PROTOCOL`, `Perfil`,
   `Capacidade`, `ProfileAPI`, `Ganchos`, erros (`ProtocoloIncompativel`).
2. `aya/capabilities.py` vira **adaptador fino** do `profile_sdk` — as 15
   funções de consulta continuam (é o que 15 call sites usam hoje), mas
   alimentadas pelo `Perfil`.
3. Descoberta por `importlib.metadata.entry_points("aya.profiles")`;
   `AYA_PROFILE` só como override.
4. `aya profile check` + versão em `aya.__version__`.

**Aceite:** perfil de teste (`tests/perfil_de_teste.py`) migra para o formato
novo e **o perfil antigo continua funcionando** por um adaptador de
compatibilidade (que E8 remove). `protocol` errado dá erro de uma linha com ação.

### E3 — Config tipada (matar `extras` adivinhado)

1. Núcleo expõe `Config.secao(nome) -> BaseModel` a partir dos modelos
   declarados em `Capacidade.config`; o núcleo **não** importa os modelos.
2. `aya_personal/config.py::secao()` (o adivinhador objeto→dict→default) morre.
3. `ENV_MAP` do perfil vira dado declarado (`env=[("AYA_AGENDA_ENABLED","agenda.enabled","bool")]`),
   aplicado pelo núcleo — some `apply_env` + `materializar`.
4. Painel (`control/settings.py`) usa o mesmo schema, sem `capabilities.config_models()`.

**Aceite:** `profile check` valida todas as seções; seção inválida falha no boot
com caminho do campo; `control/settings` perde 1 código de caminho.

### E4 — Domínio fora do núcleo (F2.2, agora possível)

1. As 10 rotas `/backlog/*` vão para o perfil (`Capability.routes`), o núcleo
   segue servindo em paralelo (passo b), depois `rotas/legado.py` sai (passo c).
2. `memory/store.py`: `backlog_items` + migrações v8/v10/v13 saem para o
   migrador do perfil (E6; se E6 não estiver pronto, mover para `migracoes_do_perfil`).
3. Tirar as citações de domínio: `config/core.py`, `cli_commands.py`,
   `control/routines.py`, `control/settings.py`, `skills/store.py`,
   `controller/orchestrator.py`, `controller/contract.py`.
4. `index.html`: o bloco `#view-backlog` sai (a view já é mecanismo do perfil).

**Aceite:** `grep -ri backlog aya/ --include=*.py` = 0 (fora de comentário
justificado). **235 referências em 16 módulos** hoje (medido em
2026-12-06; `grep -rci backlog aya --include=*.py`).

### E5 — Mixins → serviços + ganchos (o coração da v2)

Um mixin por PR, na ordem de acoplamento crescente. **`PersonalContract` é o
termômetro: encolhe a cada PR e morre no último.**

| # | Sai de | Vira |
|---|---|---|
| E5.1 | `PersonalServicesMixin` (65) | `servicos` no `api` (o núcleo instancia) |
| E5.2 | `PersonalCommandsMixin` (215) | handlers `(ctx, arg)` por comando |
| E5.3 | `PersonalInitiativeMixin` (200) | `ganchos.ao_turno` |
| E5.4 | `PersonalAutomationsMixin` (94) | `ganchos.ao_automatizar` por id |
| E5.5 | `BriefingMixin` (411) | `BriefingService` + automações declarativas |
| E5.6 | `CareerMixin` (149) | `CareerService` |
| E5.7 | `BacklogMixin` (418) | `BacklogService` + `ganchos.ao_subir/ao_descer` |

Regras:

- O núcleo perde `_start_profile_workers`, `_stop_profile_workers`,
  `_handle_profile_command` genérico, `_automation_*` de domínio e o
  `orchestrator_base` deixa de compor mixins.
- Nenhum `getattr(self, "start_backlog")`. Nenhum `elif` de domínio.
- `controller/contract.py` (401 linhas, 52 `@abstractmethod`) morre ao fim de E5;
  o tipo de cada serviço passa a ser o `Protocol` do que ele usa.

**Aceite:** `Capability.mixins` deixa de existir; `Orchestrator` não tem
atributo de domínio; perfil composto só por `api`.

### E6 — Banco por perfil

1. `api.Banco` com `aplicar(versao, fn)`, `conn`, `namespace`.
2. Perfil migra `backlog`/`tasks`/`runs` para `aya_personal.db` com script de
   cópia única (`aya profile migrate-db`), idempotente e com backup.
3. `memory/migracoes/` vira pasta versionada no núcleo (`v1..v13` como estão),
   separada de `store.py`.

**Aceite:** banco novo do zero em `tmp_path` cria v13; banco antigo do usuário
migra com `migrate-db` sem perder linha (contagem antes/depois no log).

### E7 — Catedrais que atrapalham leitura (só o necessário)

Só o que E5 não destravou: `serve/app.py` (672, 53 repasses → tabela
`CAPACIDADES` + `__getattr__`, F3), `controller/commands.py::_handle_command`
(124 → catálogo, F6.3), `agent/runtime._run_turn` (205, F6.1). O resto
(`textual_app.py`, `automation_builder`) fica registrado no plano antigo, sem
urgência — não é o que apodrece o contrato.

**Aceite:** `app.py` < 250 linhas; zero repasse manual; `contract.py` não existe.

### E8 — Remover a compatibilidade

1. Adaptador de perfil antigo (`Capability` legado) sai; `protocol < 2` recusa.
2. `docs/perfil.md` reescrito como **especificação do protocolo 2**, não como
   tour de campos.
3. `aya-profile-template` publicado com perfil mínimo ponta a ponta.

**Aceite:** instalar o template num venv limpo e ver `aya profile check` verde
é a documentação executável.

### E9 — Release 2.0

- `aya.__version__ = "2.0.0"`, `PROTOCOL = 2`, tag, `CHANGELOG.md`.
- `aya-personal` fixa `aya-assistant>=2,<3` e passa a ser o caso de teste real
  do contrato (o CI do público passa a instalar o **template**, não o pessoal).

**Aceite:** dois repos independentes, um venv, zero duplicação.

---

## 6. Métricas de sucesso

| Métrica | Hoje | Meta v2 |
|---|---|---|
| Portas de acoplamento | 3 (`Capability`, `mixins`, `extras`) | 1 (`Perfil`/`api`) |
| Campos `Any` no contrato | 18 em `Capability` | 0 (tudo `Protocol`/modelo) |
| `controller/contract.py` | 401 linhas, 52 abstracts | 0 (deletado) |
| Mixins de perfil no `Orchestrator` | 7 (1.487 linhas) | 0 |
| `backlog` no núcleo | 235 refs / 16 módulos | 0 |
| Migrações de domínio em `store.py` | 3 (v8/v10/v13) | 0 |
| `serve/app.py` | 672 linhas / 44 `getattr` | < 250 / 0 |
| `server.py` | 1.831 / `do_POST` 343 | < 400 / < 60 |
| Espelho de código | 33.373 linhas duplicadas | 0 |
| Versão de contrato | não existe | `PROTOCOL=2` + `profile check` |
| Instalação do perfil | shim por symlink | entry point |

---

## 7. Riscos

| Risco | Mitigação |
|---|---|
| Quebrar o perfil em produção (uso diário real) | E4/E5 rodam com núcleo e perfil **em paralelo** (passo b antes de c), e o adaptador de compatibilidade só sai em E8 |
| `mypy` perder cobertura ao matar `contract.py` | cada serviço extraído leva seu `Protocol` no mesmo PR; zero `Any` novo no diff |
| Migração de banco do usuário | `migrate-db` idempotente, backup `.bak`, contagem antes/depois, e o perfil cai no banco antigo se a cópia falhar |
| Trabalho longo sem entregar valor | E0+E1+E2 já entregam: um repo em vez de dois, árvore verde, contrato versionado |
| Perfil com unit tests mas integração quebrada | job `perfil` no CI com o perfil de teste + E8 com o template instalado num venv limpo |

---

## 8. O que **não** fazer

- **Não reescrever o motor.** ~19.600 linhas de integração verificada; a
  reescrita mantém dois motores no ar durante meses e não corrige a causa (o
  acoplamento, que é do perfil).
- Não trocar `http.server`, `sqlite3`, `tomllib` ou `ast` por dependência nova.
- Não mexer no `index.html` (3.139 linhas) além do bloco do backlog (E4).
- Não levar `textual_app.py` (1.326) para E7: é dívida registrada, não gargalo
  do contrato.
- Não reintroduzir "desligado por padrão" no núcleo: o que é domínio sai de vez.
- Não deixar espelho automático como plano B: se o contrato existe, o espelho é
  desnecessário; mantê-lo esconde drift em vez de denunciar.

---

## 9. Como começar (próximas 3 sessões)

1. **Hoje:** E0.1 — ligar `rotas.despachar` no `server.py`, atualizar
   `baseline-tamanho.toml`, commit. É o único item que desbloqueia tudo.
2. **Sessão 2:** E0.2–E0.4 (campo `routes`, `test_camadas`, job `perfil` no CI).
   Árvore verde em `main`.
3. **Sessão 3:** E1 — apagar `Aya-pessoal/aya/` e fazer o perfil depender do
   motor. A partir daí existe **um** motor, e a v2 tem onde acontecer.
