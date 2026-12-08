# Changelog

Formato: [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).
Versionamento: [SemVer](https://semver.org/lang/pt-BR/).

## [Unreleased]

### Added

- `LICENSE` (MIT) e este changelog: o `pyproject.toml` já declarava MIT sem o
  arquivo no disco.
- Guarda de tamanho no CI: `tests/test_tamanho.py` roda a mesma verificação de
  `scripts/checar_tamanho.py`, e o job `lint` executa o script. O baseline
  congelado passa a ser cumprido pelo CI, não só documentado.
- Pendências: o `pi` virou **executor plugável** (`aya/pendencias/executor.py`).
  O backlog continua no motor; sem `[pi] enabled` (ou sem outro executor) os
  itens continuam listáveis e editáveis, e só o despacho falha com mensagem de
  ação.
- `tests/test_docs.py`: todo caminho `aya/...` citado em `AGENTS.md` tem de
  existir no disco.
- Briefing declarativo: `aya/control/briefing.py` (`BriefingSpec`,
  `BriefingResultado`, `compor()`, `executar()`, `spec_do_perfil()`) e o campo
  `Capability.briefing_specs` + acessor `briefing_spec()`. O motor executa
  reserva de slot, janela, composição, entrega e `record_run`; o perfil só
  declara o conteúdo. Não existe mais `BriefingMixin` no perfil.
- `tests/test_briefing_contrato.py` e `tests/test_briefing_declarativo.py`: o
  mecanismo isolado e o caminho pelo scheduler com spec de perfil.

### Changed

- `ToolContext` deixou de conhecer domínio: as seções `agenda`, `estudos` e `x`
  saíram do núcleo e chegam genericamente por `ToolContext.secao("agenda")`.
  O perfil lê o mesmo dicionário cru de `Config.extras`; o motor não sabe o nome
  de nenhuma seção.
- `controller/scheduler.py`: resolve a `BriefingSpec` do perfil **antes** do
  registry de métodos e delega a `aya.control.briefing.executar`; retry,
  `_automation_result` e notificação de falha continuam iguais.
- `controller/orchestrator.py` perdeu `start_briefing`, `_briefing_task` e
  `_briefing_last_attempt`; o relógio entre tentativas é o atributo declarado no
  `BriefingSpec`.
- `telegram/service.py`: o boot headless usa `start_automations()` em vez de
  `start_briefing()`.
- `controller/intents.py::parse_pending_intent` de 155 para 83 linhas, com os
  blocos extraídos em `_intencao_de_projeto_e_item`, `_intencao_so_de_projeto`,
  `_intencao_de_editar_item` e `_intencao_de_adicionar` (mesmo comportamento).
- `agent/tools/pendencias.py::build_pending_tools` de 82 para 17 linhas
  (`_descricao`, `_parametros`), mesmo schema e mesma descrição.
- `AGENTS.md` e `docs/README.md`: doutrina motor=mecanismo/perfil=dado, mapa do
  código com `control/briefing.py` e o executor, e o plano novo no índice.

### Fixed

- `AGENTS.md` afirmava que `tests/test_tamanho.py` rodava a verificação de
  tamanho; o teste não existia. Agora existe e o CI o executa.
- `docs/prompt-correcoes.md` citava schema v13; o real é v14.
- `scripts/checar_tamanho.py --atualizar` não sobe mais teto por acidente: só
  baixa; subir exige `--aceitar-crescimento`, para não transformar regressão em
  baseline novo.

## [0.1.0] - 2026-12-07

- Primeiro corte do motor como repositório próprio (`aya-assistant` 0.1.0):
  motor genérico, perfil como pacote separado (`aya.profiles`).
