# Prompt — próxima sessão (handoff de 2026-12-07)

> Cole este arquivo (ou o bloco abaixo) como primeira mensagem da próxima
> sessão. Ele é auto-suficiente: estado, decisões, achados verificados e a
> ordem do trabalho. Números escritos à mão envelhecem — meça antes de agir.

---

## Prompt

Você está continuando o trabalho nos dois repos da Aya:

- **Motor:** `~/GitHub/Aya` (pacote `aya-assistant`) — mecanismo genérico.
- **Perfil:** `~/GitHub/aya-perfil` (pacote `aya_personal`) — dado e configuração de uma pessoa.

### Doutrina (decidida, não reabra)

> **Motor = mecanismo. Perfil = dado e configuração pessoal.**

Consequências que já estão no código:
- Pendências ficam no **motor** (são mecanismo). O `pi` é **executor plugável** (`aya/pendencias/executor.py`); sem executor, listar/editar/sincronizar funcionam e só o despacho falha com `SEM_EXECUTOR`.
- Briefing é **declarado**: o perfil publica `BriefingSpec` em `Capability.briefing_specs`; o motor executa (`aya/control/briefing.py`).
- Comandos do perfil são **handlers de módulo** (`commands_bodies.py`), não mixin.
- O núcleo não conhece nome de seção de domínio: `ToolContext.extras` + `secao("agenda")`.

### Estado ao fim da sessão anterior

**Motor:** branch `refatoracao-motor-mecanismo`, 8 commits à frente de `main`, árvore limpa.
Verificado: 495 testes, ruff limpo, mypy 161 arquivos, `checar_tamanho` e `checar_camadas` verdes.
Os 8 commits: LICENSE/CHANGELOG; guarda de tamanho no CI; `pi` plugável; `ToolContext` sem domínio; briefing declarativo; `parse_pending_intent` 155→83; `test_docs`+schema v14; doutrina+plano M1–M6.

**Perfil:** **NÃO commitado** (decisão do usuário: commits só no motor por enquanto).
561 testes verdes, ruff/mypy limpos. A árvore contém **o trabalho pendente do usuário** (a tela de pendências saiu do perfil e foi para o motor) misturado com o da sessão. **Não reverta nem faça stage disso sem perguntar.** O `AGENTS.md` e `test_personal_registrado.py` do perfil têm os dois trabalhos no mesmo diff.

### Bugs verificados no perfil — corrigir primeiro

Estes foram confirmados por medição, não são suspeita:

1. **`aya_personal/web/` não existe**, mas `aya_personal/__init__.py:21` aponta `VIEWS["dir"]` para lá. Ou crie o diretório, ou remova o `VIEWS` (a tela de pendências já é do motor).
2. **`XClient` quebra com dict real.** `tools_x.py` passa `ctx.secao("x")` (dict) para `XClient`, que faz `self.cfg.enabled` (`x/client.py:48`) → `AttributeError`. `tools_agenda.py` valida com `validar(...)`; `tools_x` não. Os testes passam modelo e escondem o bug.
3. **`focus.path` é sempre `""`.** `services.py:31` lê `getattr(cfg, "focus")`, mas `Config` não tem `focus` — a seção mora em `extras`. `FocusConfig.path` e `AYA_FOCUS_PATH` são inertes.
4. **Scripts byte-idênticos ao motor e quebrados no perfil:** `scripts/build-dmg.sh`, `scripts/install-linux.sh`, `scripts/branches-protegidas.sh`, `scripts/repro_push_to_talk.py`, `packaging/mac/Info.plist`. Os dois primeiros apontam para `$RAIZ/aya/...` (inexistente no perfil) e instalam `-e .` sem o motor. Apagar do perfil ou mover de vez para o motor.
5. **`.env.example` do perfil é cópia do motor** (diff ignorando comentários = vazio). Reduzir às variáveis de domínio.
6. **Ativos sem uso versionados:** `ref.png` (24 KB) e `tests/fixtures/vad_ruido_e_fala.npz` (192 KB, nenhum teste do perfil usa).
7. **Funções mortas:** `due_slot`, `evening_due`, `market_due` só aparecem nos testes; `career_due` só em `career/__init__.py` e teste. O `Automation.in_window` do motor já cobre a regra.
8. **Testes do motor morando no perfil:** `test_orchestrator.py` (1.982 linhas), `test_serve_web.py` (1.348), `test_config.py` (699), `test_scheduler.py` (545), `test_control_automations.py` (448) = 5.022 linhas testando `aya.*`. Mover para o motor ou justificar com `# so motor`.
9. **`astronomy-engine` está no `pyproject` do motor, mas nenhum módulo de `aya/` usa.** Só `aya_personal/focus.py` importa. Ou vira mecanismo (M6), ou sai do motor e entra no perfil.
10. **Perfil 2 commits à frente do `origin/main`; branch do motor sem upstream.** O CI do perfil clona `talitadeoa/Aya` do GitHub — sem push/PR, o que o perfil usa não existe publicado.

### Próximo trabalho de mecanismo (M3–M6)

| Fase | Move para o motor | Linhas | Como |
|---|---|---|---|
| **M3** | `mixin_initiative.py` (200), `mixin_automations.py` (94), `mixin_career.py` (149) | 443 | corpo callable: `routine_handlers` passa a aceitar callable; campo novo `automation_handlers` (ou `Automation.handler`) no motor roda claim, janela, retry, `record_run` e entrega |
| **M4** | `agenda/client.py` (279), `estudos/client.py` (123), `x/client.py` (137), `finance/quotes.py` (89), `career/sources.py` (326) | 954 | campo novo `providers`: `url`, `params`, `auth` (env/arquivo/oauth2_refresh), `parse`; motor executa, isola falha e normaliza. Mata duas cópias de `_load_env_file`/`_headers`/`_query` |
| **M5** | `career/score.py` (617), `career/service.py` (351), `mixin_career.py` (149) | 1.117 | `scorers` por critérios declarados (pesos, vocabulário, filtros); ~300–350 linhas de vocabulário ficam no perfil |
| **M6** | `focus.py` (247) | 247 | store de foco com janela/expiração + astronomia no motor; perfil declara rituais |
| extra | `tasks/store.py` (144), `finance/watchlist.py` (84), store do focus (~82), estado do career (~97) | ~407 | store JSON genérico (escrita atômica, dedupe, claim) como serviço do motor, no padrão de `pendencias` |

Campos que já existem e devem bastar: `routine_handlers` (mudar tipo), `config_models`, `automations`, `briefing_specs`. Campos novos: `automation_handlers`, `providers`, `scorers`, `user_skills` (a doc do perfil afirma que existe; não existe — hoje `automation_targets.py:59-63` contorna chamando `register_targets`/`register_user_skill_methods` direto).

### Regras da casa

- **Verificação uma vez, no fim:** `.venv/bin/python -m pytest`, `.venv/bin/ruff check ...`, `.venv/bin/mypy`, e no motor também `scripts/checar_tamanho.py` + `scripts/checar_camadas.py`.
- **Comentários em ASCII sem acento**; UI, mensagens e testes em português.
- **`--atualizar` do guarda de tamanho só baixa teto.** Subir é `--atualizar --aceitar-crescimento`, decisão explícita. Função nova acima de 60 linhas falha.
- **`test_docs.py`** no motor: caminho citado entre crases em `AGENTS.md`/`docs/README.md` tem de existir.
- **Doc viaja junto:** mudança estrutural corrige `AGENTS.md` na mesma mudança.
- **Não mover pendências para o perfil.** **Não criar mixin novo no perfil** — se falta gancho, o conserto é no motor.
- **Números à mão envelhecem:** o que importa é a saída dos comandos, não a prosa dos planos.
- Pergunte antes de commitar o perfil (o usuário está decidindo o que é dele vs. da sessão).

### Leitura obrigatória no começo

1. `~/GitHub/Aya/AGENTS.md` — manual do motor (doutrina, mapa, armadilhas).
2. `~/GitHub/Aya/docs/plans/2026-12-07-refatoracao-organizacao.md` — o plano vivo com a tabela M1–M6 e o que já foi entregue.
3. `~/GitHub/aya-perfil/AGENTS.md` — manual do perfil (4 mixins restantes, CI).
4. `~/GitHub/Aya/aya/control/briefing.py` — o padrão de mecanismo declarativo a repetir em M3.

### Ordem sugerida

1. Corrija os bugs 1–3 do perfil (runtime de verdade) + apague os duplicados 4–7.
2. Decida os testes 8 e a dependência 9.
3. Faça M3 no motor, com testes em `tests/com_perfil/`, e remova os 3 mixins do perfil.
4. Suba os commits do motor (proxy: `git push -u origin refatoracao-motor-mecanismo` ou PR).
5. Só então M4 → M5 → M6.
