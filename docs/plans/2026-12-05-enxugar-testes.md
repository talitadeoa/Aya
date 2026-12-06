# Plano — enxugar a suite de testes

> **Status: proposta, nada aplicado.** Numeros medidos em `12b14a6` com
> `.venv/bin/python -m pytest -q --durations=0` e
> `.venv/bin/python -m pytest -q --cov=aya --cov-report=term`.
> Nao e uma proposta de "apagar teste": e uma proposta de **parar de escrever
> teste do jeito mais caro**, e gastar o que sobrar onde hoje nao se testa nada.

## Diagnostico em uma frase

A suite tem forma errada mais do que tamanho errado: **1.158 testes, 19.665 LOC
(0,59 do produto), 69% de cobertura e ~115 s** — e os cinco arquivos mais
grandes (orchestrator, textual_app, serve_web, control_api, telegram; 5.609 LOC,
~29%) concentram o esforco, enquanto os modulos que mais quebraram em producao
estao entre **9% e 39%** (`controller/voice.py`, `controller/initiative.py`,
`controller/speech.py`, `interface/terminal.py`).

### Baseline (fonte da verdade para "enxugou")

| Metrica | Hoje |
|---|---|
| arquivos `tests/test_*.py` | 61 |
| testes coletados | **1.158** |
| LOC em `tests/test_*.py` | **19.665** |
| LOC de suporte (`conftest` + `agenda_de_teste` + `rotinas_de_teste`) | 577 |
| LOC de fakes/helpers dentro dos arquivos de teste | 2.590 |
| LOC em `aya/` | 33.389 |
| razao teste/produto | **0,59** |
| cobertura de `aya/` | **69%** |
| tempo da suite (`-q`, 1 processo) | **~115 s** |
| `def test_` com <= 3 linhas | 85 |
| ocorrencias de `"..." in <html|js|css|texto>` | **238** |
| testes que so conferem arquivo estatico | **25** |
| testes que tocam membro privado (`obj._x`) | **209** (131 linhas de `assert`; 16 arquivos) |
| usos de `@pytest.mark.parametrize` | 6 |

### Consequencia do desequilibrio

| Sintoma | Medido |
|---|---|
| `test_serve_web.py` protege | `serve/web.py` (166 linhas) + HTML/JS/CSS (5.576 linhas) — **1.086 LOC de teste ao redor de 238 buscas de substring** |
| `test_textual_app.py` custa | **19,4 s** de tempo de chamada, quase todo em `app.run_test()` (53 testes, `pilot.pause()` a cada tecla) |
| `test_control_api.py` custa | **10,3 s** so de teardown, porque cada um dos 54 testes sobe `ControlCenter` + `ServeServer` numa porta |
| `test_orchestrator.py` acopla | 53 dos 75 testes tocam `orch._privado`; 264 LOC de fakes locais |
| cobertura onde doi | `voice.py` 9%, `initiative.py` 36%, `speech.py` 32%, `terminal.py` 19%, `tts/manager.py` 39% |

## Regras do jogo (valem para todo item)

1. **Nenhum teste sai sem substituto ou sem prova.** Cada remocao entra no
   mesmo PR que (a) move o caso para o lugar certo, (b) cobre o mesmo ramo por
   outro caminho, ou (c) registra no PR "isto nao e comportamento, e copy".
2. **Piso de cobertura por modulo, nao global.** `scripts/baseline-cobertura.toml`
   congela o percentual de cada modulo. PR que derruba qualquer modulo falha —
   entao "enxugar" nunca pode virar "sumir com a cobertura".
3. **Um PR por item.** `ruff` + `mypy` + `pytest` verdes na entrada e na saida.
   Se o PR muda comportamento, ele nao e deste plano.
4. **Teste novo entra ja no formato barato**: `parametrize` para variacao de
   dado, unidade pura para regra, integracao so no funil (o fio de verdade).
5. **Sem dependencia nova.** Medicao e fakes compartilhados usam `ast` e a
   stdlib. `pytest-xdist` e opcional e experimental (ver P6.3), nao pre-requisito.

---

## P0 — Instrumentar e congelar o baseline (meio dia)

Sem isso, "enxugou" e opiniao.

### P0.1 — `scripts/metricas_testes.py`

Script stdlib (`ast`, sem dep nova) que imprime a tabela que gerou este plano:

```
arquivo | testes | LOC | estatico | substring | privado | segundos
```

- `estatico`: teste que le `static_asset`/`_html()`/`_temas_css()`.
- `substring`: conta `" in texto|js|corpo|css|html|fonte"`.
- `privado`: teste com assercao em atributo `_x`.
- `segundos`: parse do `--durations=0` (flag `--durations arquivo.txt`).

CI (job `lint`) roda e publica no log; nao falha. Falha so o **P0.2**.

### P0.2 — `scripts/baseline-cobertura.toml` + gate

- `coverage json -o coverage.json` e compara **por arquivo** com o baseline.
- Falha se `hoje + 1pp < baseline`; se o modulo subiu, o PR atualiza o baseline
  (`--atualizar`), no mesmo espirito do `baseline-tamanho.toml` do
  `docs/refatoracao.md`.
- Baseline inicial = a tabela por modulo medida hoje (69% no total).

### P0.3 — Marcadores de pytest

Em `pyproject.toml`:

```toml
[tool.pytest.ini_options]
markers = [
  "slow: > 0.5 s (roda no CI, nao no laco local)",
  "macos: depende de clang/sips/say",
  "model: carrega modelo (onnx/silero/whisper)",
  "servidor: sobe HTTP em porta efemera",
]
addopts = "-q -m 'not slow or slow'"
```

- `test_app_dmg.py` -> `macos`; `test_audio_segmenter` (o caso Silero) ->
  `model`; `test_serve*`/`test_control_api` -> `servidor`.
- **Aceite:** `pytest -q -m "not macos and not model"` roda em Linux no CI
  atual sem `skip` manual; `pytest -q -m "macos or model"` e job separado.

---

## P1 — Matar a duplicacao estrutural (~120 testes)

Medido: 19 grupos de testes com **corpo estruturalmente identico** (mesma
forma, so o literal muda) = 41 testes; e 85 testes de <= 3 linhas.

### P1.1 — Tabela unica para as matrizes de rota

`test_control_api.py` (54 testes, 962 LOC) hoje e uma matriz `rota x (401/503/
404/422)` escrita a mao. Vira:

```python
CASOS_ERRO = [
    ("POST", "/control/api/provider", {"provider": "x"}, 422, "provider_invalido"),
    ("POST", "/control/api/thinking", {"level": "x"}, 422, "thinking_invalido"),
    ("POST", "/control/api/automations", {"id": "x"}, 404, "not_found"),
    ...
]

@pytest.mark.parametrize("metodo,rota,corpo,status,code", CASOS_ERRO)
def test_matriz_de_erro(api, metodo, rota, corpo, status, code):
    r = api.pedir(metodo, rota, corpo)
    assert (r.status, r.json()["code"]) == (status, code)
```

Grupos que entram aqui (nomes reais, conferidos):
- `test_patch_fonte_do_audio_invalida_422` + `test_patch_settings_campo_sensivel_422`
- `test_rotina_aceita_so_enabled` + `test_automacao_payload_invalido_422`
- `test_rodar_rotina_sem_handler_e_404` + `test_post_provider_desconhecido_e_422`
- `test_automacao_desconhecida_404`, `test_rodar_agora_sem_id_400`,
  `test_rodar_agora_id_desconhecido_404`, `test_rodar_agora_motor_ocupado_409`
- os tres `test_*_sem_control_token_503` (`api`, `session`, `automacoes`)
- `test_serve.py`: `test_model_invalido_vira_400` + `test_model_vazio_e_recusado`;
  `test_model_busy_vira_409` + `test_turn_ocupado_devolve_409`

### P1.2 — Mesmo tratamento nos grupos pequenos

`test_control_secrets` (3 testes de validacao de 3 LOC), `test_secrets` (2+2),
`test_control_settings` (4+2), `test_routines_gate` (2+2), `test_skills` (2),
`test_smalltalk` (2), `test_control_runs` (2), `test_providers_presets` (2),
`test_automation_builder` (`parse_time` 2), `test_telegram` (`/modelo` 2).

Cada grupo vira **um** `parametrize`. Regra: o `id` do caso tem de dizer o que
falhou (`ids=`) — senao o custo de diagnostico anula o ganho.

**Aceite P1:** `-R 41 -q` confere `-41` testes e `-~300` LOC; cobertura por
modulo identica (o gate de P0.2 prova).

---

## P2 — Podar `test_serve_web.py` de 46 para ~20 (~600 LOC)

O arquivo gasta 1.086 LOC para conferir que uma string existe em
`index.html` (3.139 linhas) e `shared.js` (495). Isso nao testa a Aya; testa
que ninguem renomeou uma variavel.

### P2.1 — Substituir 25 testes de "estatico" por 4 contratos

| Contrato | O que garante de verdade |
|---|---|
| `test_nenhum_id_repetido_e_todo_seletor_resolve` | ja existe, manter (2 testes -> 1) |
| `test_js_das_duas_telas_parseia` | ja existe (`node --check`), manter |
| `test_temas_cobrem_variaveis_e_contraste` | funde `test_cada_tema_tem_todas_as_cores` + `test_contraste_dos_temas` + `test_nenhuma_cor_solta_fora_dos_temas` |
| `test_catalogo_de_comandos_bate_com_o_despacho` | ja existe em `test_command_catalog.py`, **nao duplicar aqui** |

**Saem** (25 testes, ~480 LOC): `test_botoes_novos_do_header`,
`test_camada_de_forma_compartilhada`, `test_controle_do_header_tem_uma_altura_so`,
`test_barra_de_telas_so_no_celular`, `test_tela_de_automacoes_no_html`,
`test_rotinas_continuas_na_tela_de_automacoes`, `test_el_achata_listas_de_filhos`,
`test_botao_de_voz_no_html`, `test_modo_voz_grava_wav_no_navegador`,
`test_enter_solta_a_gravacao_do_navegador`, `test_enter_do_modo_voz_nao_silencia`,
`test_paleta_de_comandos_no_html`, `test_icone_da_aya_nas_duas_telas`,
`test_seletor_de_tema_em_shared_js`, `test_cards_do_aside_tem_seta_de_recolher`,
`test_card_do_motor_abre_o_menu`, `test_cartao_do_motor_mostra_rotulo_e_raciocinio`,
`test_historico_redesenha_o_raciocinio_do_turno`, `test_reacao_da_aya_vira_selo_na_bolha_da_pessoa`
(e afins).

**Nao vao sumir sem casa.** Cada um desses vira **um caso do harness de navegador**
(`tests/harness_*.mjs` ja existe o precedente e `[browser]`/playwright e extra):
um teste por *fluxo* (abrir `#automacoes`, marcar um checkbox, ver a chamada
`POST /automations/set`; gravar voz e ver o WAV sair; trocar tema e ver
`data-theme`) cobre 8 dos 25 de uma vez. Enquanto o harness nao existir, esses
fluxos ficam **descobertos e declarados** — nao ficam falsamente cobertos.

### P2.2 — Cortar as assercoes de copy dentro dos testes que ficam

238 assercoes de substring; manter so as que expressam contrato com o motor
(nome de evento, `id` publico, `code` de erro). As ~120 que so repetem texto de
rotulo (`"automações" in texto`, `"enviar" in corpo`) saem: um teste de tela
deve falhar quando a tela quebra, nao quando a copy muda.

**Aceite P2:** `test_serve_web.py` <= 20 testes, <= 480 LOC; nenhum teste sem
`assert` de comportamento (HTTP/estado/JS executado); `node --check` continua no
CI.

---

## P3 — Desacoplar `test_orchestrator.py` e `test_textual_app.py` (~700 LOC, ~15 s)

### P3.1 — Quebrar o god test em tres

Hoje: 75 `def test_`, 1.588 LOC, 264 LOC de fakes; 53 dos 75 tocam membro privado.

| Arquivo novo | Conteudo | Testes |
|---|---|---|
| `test_orchestrator.py` | funil de verdade: turno, sessao, eventos, permissao (o que a UI consome) | ~18 |
| `test_controller_commands.py` | `/comando` -> efeito (via API publica, `_handle_command` no maximo como ponto de entrada documentado) | ~14 |
| `test_controller_units.py` | `prompt.py` (prefixo estavel/dinamico), `initiative.py`, `speech.py` — unidade pura, sem fake de UI | ~20 |

- **Saem** os testes que asseveram detalhe privado sem comportamento por tras:
  `test_quick_reply_ignores_real_requests` (`_quick_reply`),
  `test_eco_key_cai_no_chines_quando_a_config_e_estranha` (`_echo_key`),
  `test_preferences_block_reads_brain` (`_preferences_block`),
  `test_status_reports_state` + `test_user_name*` (se o efeito ja for coberto
  por `/status` e pelo prompt, o getter nao precisa de teste proprio).
- **Ficam** os que provam invariante: `_routine_on`/gate unico (regra escrita no
  `AGENTS.md`), permissao, `always` por sessao, proatividade muda em `serve`.

### P3.2 — `test_textual_app.py`: 19,4 s -> ~7 s

51 testes; **cada** um sobe `app.run_test()` + `pilot.pause()` (0,3-4 s). O que
e regra de teclado pode ser unidade pura, sem Textual:

- `test_shortcuts_work_with_voice_and_modals` (4,0 s, 18 teclas, 3 assercoes)
  vira **uma** tabela `tecla -> efeito esperado` sobre o handler, e **um** teste
  de fumo com `run_test` provando que o binding existe.
- Cada `test_paleta_*`, `test_tab_*`, `test_f6_*`, `test_modal_*`,
  `test_arrastar_*`, `test_clicar_*` que so muda tecla/estado vira caso de
  `parametrize` numa unica sessao de app (`@pytest.fixture(scope="module")` com
  `run_test` reaproveitado) — hoje sao 30 aberturas de app.

**Aceite P3:** `test_orchestrator.py` <= 40 testes (somados, <= 900 LOC);
`test_textual_app.py` <= 28 testes e <= 8 s; testes que tocam `_privado` caem
de 209 para <= 80, cada um com justificativa no docstring ("gate unico",
"contrato de fio").

---

## P4 — Fakes compartilhados (~250 LOC, -1s/arquivo)

Medido (duplicacao real entre arquivos, nao suspeita):

| Fake | Copias | Arquivos |
|---|---|---|
| `FakeTarget` | 5 | control_api, remote_client, serve, serve_instances, serve_web |
| `FakeClient`/`_FakeClient` | 4 | cli, orchestrator, serve_app, turns_events |
| `FakeUI` | 3 | cli, orchestrator, turns_events |
| `FakeTelegram` | 3 | orchestrator, scheduler (+ `test_telegram`) |
| `_cfg` / `cfg` local | 7 + 7 | audiobook, catalog, pi, profile, roles, telegram, whatsapp… |
| `_pedir` (HTTP) | 3 | serve_instances, serve_voice, serve_web |
| `FakePi` | 2 | pessoal_backlog, pi |

### P4.1 — `tests/fakes.py`

`FakeTarget` **unico** com o superset dos campos observados (`health`, `sessions`,
`models`, `switch_model`, `search`, `turn`, `decide`, `abort`, `run_awaitable`,
`set_language`, `translate_echo`, `backlog*` opcional) e os contadores que os
testes já usam (`turnos`, `decisoes`, `abortos`). `FakeClient` unico com
`prompt_async` roteirizado. `_cfg(**overrides)` unico em `tests/fakes.py`, e
`cfg` de `conftest.py` passa a delegar nele.

**Cuidado:** `FakeTarget` do `test_control_api` difere de proposito (`health`
como lambda). Manter o superset e deixar o teste **sobrescrever** o atributo;
o que nao pode e ter cinco classes que divergem em silencio — ja ha um `busy`
numa e nao em outra.

### P4.2 — `_pedir` unico

Hoje tres copias do helper HTTP com pequenas variacoes (`_pedir`, `pedir`,
`_pedir_com_cookie`). Vira `tests/http_de_teste.py` com
`pedir(base, metodo, caminho, corpo=None, token=None, cookie=None) -> (status, json, headers)`.

**Aceite P4:** ~250 LOC a menos; nenhum arquivo de teste define `class Fake*`
que exista em `tests/fakes.py`.

---

## P5 — Fixtures caras: cortar teardown e porta

### P5.1 — `test_control_api`: 10,3 s de teardown

Cada teste sobe `ControlCenter` + `ServeServer` numa porta e derruba. Duas
mudancas:

- **Escopo de modulo** para o servidor (`setup` de modulo), com `store`/`env`
  recriados por teste so onde o teste escreve. Os 54 testes sao leitura em 80%
  dos casos (`overview`, `health`, `skills`, `runs`, `providers`, `secrets`).
- Testes que **so** exercitam regra do `ControlCenter` (`test_automations_*`,
  `test_rotina_*`, `test_proativo_*`) saem do HTTP e chamam o centro direto: o
  transporte ja esta provado em `test_serve.py`.

Meta: 12,0 s -> <= 4 s.

### P5.2 — Um servidor para a familia `serve_*`

`test_serve.py` (6,9 s), `test_serve_instances.py` (3,8 s),
`test_serve_voice.py` (3,5 s), `test_serve_web.py` (11,2 s) sobem quatro
servidores independentes. Um fixture `scope="session"` em `conftest.py`
(`servidor_de_teste`) com `Target` configuravel por teste elimina ~10 s.

**Aceite P5:** suite total <= 75 s antes de mexer em marcadores.

---

## P6 — Gastar o que sobrou (a parte que importa)

Enxugar sem isto e so perder protecao. Alvo: **+10pp nos modulos abaixo**, com
teste barato (unidade pura, fake de rede, `tmp_path`), nunca com `run_test`.

| Modulo | Hoje | Alvo | O que testar (sem tocar hardware) |
|---|---|---|---|
| `controller/voice.py` | 9% | 60% | janela/silencio/estado: entra texto -> vai pro turno; sem fala -> nao manda; erro de STT -> avisa e volta a `idle` |
| `controller/initiative.py` | 36% | 65% | lembrete vencido -> fala uma vez (`claim_meta`), perdido -> reagenda, check-in nao duplica |
| `controller/speech.py` | 32% | 60% | escolha de provider TTS, texto vazio, falha do TTS nao derruba o turno |
| `interface/terminal.py` | 19% | 45% | render de evento (texto, tool, permissao) sem terminal real |
| `tts/manager.py` | 39% | 65% | fallback provider, cache, `M` silencia |
| `controller/registration.py` | 25% | 50% | perfil ausente nao inventa; perfil com secao incompleta avisa |
| `interface/ascii_art.py` | 0% | — | decidir: ou tem teste de 3 linhas, ou o arquivo nao existe |

### P6.2 — Onde **nao** cortar (invariantes do `AGENTS.md`)

Nao entram na poda, em nenhuma hipotese: permissao (os dois lados:
`auto_approve` e `shell_access`), nonce de cookie do chat vs painel, redacao de
segredo, token de `/control/api/*`, schema do SQLite e migracoes,
`(project, fingerprint)` + `page_id` do backlog, `.md` antes do TOML,
catalogo x despacho (`test_command_catalog.py`, que le `ast` — e o melhor teste
que existe aqui), e a seta `aya ↛ aya_personal`.

### P6.3 — (opcional) `pytest-xdist`

`-n auto` corta ~110 s para ~40 s, mas exige isolar `AYA_DATA_DIR` (ja isolado)
e portas (ja efemeras). Rodar **antes** como experimento em branch, medindo
falha intermitente. Se instavel, nao entra: os P1-P5 ja entregam o tempo.

---

## Alvos consolidados

| Metrica | Hoje | Depois de P1-P5 | Depois de P6 |
|---|---|---|---|
| testes | 1.158 | **~760 (-34%)** | ~800 (45 novos, baratos) |
| LOC de teste | 19.665 | **~11.300 (-43%)** | ~12.500 |
| fakes: LOC | 2.590 | ~1.900 | ~1.900 |
| cobertura total | 69% | **69% (piso)** | **~76%** |
| modulos < 40% | 13 | 13 | **<= 4** |
| suite completa | ~115 s | **~70 s** | ~70 s |
| testes de "estatico" | 25 | 4 | 4 |
| buscas de substring de copy | 238 | <= 60 | <= 60 |
| testes em membro privado | 209 | <= 80 | <= 80 |

Corte por arquivo (alvo; o gate de cobertura decide se pode):

| Arquivo | testes hoje | alvo | LOC hoje | alvo |
|---|---|---|---|---|
| `test_orchestrator.py` (+2 novos) | 75 | 40 | 1.588 | 900 |
| `test_textual_app.py` | 53 | 28 | 1.131 | 620 |
| `test_serve_web.py` | 46 | 20 | 1.086 | 460 |
| `test_control_api.py` | 54 | 30 | 962 | 560 |
| `test_telegram.py` | 36 | 24 | 954 | 650 |
| `test_token_budget.py` | 32 | 24 | 827 | 620 |
| `test_serve_voice.py` | 41 | 28 | 753 | 520 |
| `test_config.py` | 39 | 26 | 702 | 470 |
| `test_agent.py` | 26 | 18 | 656 | 440 |
| `test_dream.py` | 33 | 22 | 653 | 430 |
| `test_memory.py` | 24 | 16 | 603 | 400 |
| `test_serve.py` | 36 | 24 | 578 | 390 |
| `test_serve_app.py` | 27 | 18 | 557 | 360 |
| `test_serve_instances.py` | 22 | 15 | 481 | 320 |
| `test_scheduler.py` | 20 | 14 | 467 | 300 |
| `test_automation_builder.py` | 43 | 22 | 465 | 280 |
| `test_control_automations.py` | 38 | 24 | 448 | 300 |
| `test_skills.py` | 27 | 18 | 354 | 230 |

O resto (43 arquivos, ~6.000 LOC) fica: ja esta no formato certo, pequeno e
focado.

---

## Ordem de execucao

```
P0 instrumentar
 └─ P1 parametrizar (risco zero: mesma assercao, outro formato)
     ├─ P4 fakes compartilhados (mexe em muitos arquivos: fazer depois do P1
     │     para nao resolver conflito em codigo que ia ser reescrito)
     ├─ P2 podar serve_web
     ├─ P3 desacoplar orchestrator/textual (o maior corte de tempo)
     └─ P5 fixtures de escopo (depende de P4)
          └─ P6 cobrir o que doi
```

P1 antes de P4 de proposito: P1 reduz o numero de testes que P4 precisa tocar.
P2 antes de P3 porque P2 e mais mecanico (menos chance de perder cobertura sem
perceber). P6 por ultimo: e o unico que **adiciona**, e so faz sentido quando o
piso de cobertura (P0.2) estiver protegendo a poda.

## Riscos e mitigacao

| Risco | Mitigacao |
|---|---|
| Perder cobertura sem perceber | gate por modulo (P0.2), cobertura identica nos PRs de P1 |
| Teste de tela sumir sem substituto | o PR de P2 lista os fluxos descobertos; harness de navegador cobre na sequencia |
| `parametrize` virar teste cego (`assert status in (400,422)`) | `ids=` obrigatorio e assercao do `code` exato |
| Fixture de modulo vazar estado entre testes | so leitura no escopo de modulo; escrita recria por teste |
| Gate de cobertura virar farra de `# pragma: no cover` | `--cov-fail-under` por modulo + revisao: pragma so com justificativa na linha |
| Sumir com o teste que pega o bug de producao | nenhum caso de permissao/nonce/backlog/schema entra na poda (P6.2) |

## Definicao de pronto

- [ ] `pytest -q` <= 800 testes, <= 12.500 LOC, <= 75 s, 100% verde
- [ ] `pytest -q -m "not macos and not model"` roda em Linux (CI) sem skip manual
- [ ] `ruff` e `mypy` verdes
- [ ] cobertura por modulo >= baseline; modulos < 40% caem de 13 para <= 4
- [ ] nenhum teste que so confere substring de copy
- [ ] `tests/fakes.py` e a unica fonte de `FakeTarget`/`FakeClient`/`FakeUI`
- [ ] `AGENTS.md` (secao "Testes") e `docs/README.md` atualizados na mesma mudanca
