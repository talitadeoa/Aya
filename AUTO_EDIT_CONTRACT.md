# Aya — Contrato de Auto-Modificação

Este documento permite à Aya **editar a si mesma** de forma segura — inclusive
layout/UI. Complementa `CONTRACTS.md`. **Protegido**: mudar este arquivo exige
aprovação explícita do usuário.

## Princípios

1. **A própria Aya é um projeto.** O código-fonte vive no diretório do repositório
   (`AYA_REPO_ROOT`, padrão: raiz do projeto). Um projeto reservado `p_self`
   ("Aya (si mesma)") aponta para ele — evoluir a interface é uma tarefa como
   qualquer outra, com tarefas, execução e histórico.
2. **Edição ≠ deploy.** Nada muda na instância em execução até rebuild + restart
   explícitos. Sem hot swap silencioso.
3. **Validação antes de publicar.** typecheck → build → testes. Falha ⇒ nada é
   publicado; o diretório pode voltar exatamente ao checkpoint.
4. **Auditável e reversível.** Cada edição é um checkpoint com snapshot de conteúdo
   (funciona mesmo sem git) e, quando há git, commit + tag `aya-<checkpoint>`.
5. **Superfícies.** A Aya edita UI, layout, tokens, componentes, skills e backend.
   Arquivos `protected` (abaixo) exigem `[force]` + confirmação do usuário.

## Superfícies

```
frontend/src/**               # UI, layout, componentes              editável
frontend/src/styles/theme.css # design tokens                        editável
data/skills/<name>/**         # skills                               editável
backend/aya/**                # servidor (aplica no próximo restart) editável
backend/aya/db.py  (SCHEMA)   # schema do banco → só via migração     protegido
CONTRACTS.md, AUTO_EDIT_CONTRACT.md                                   protegido
```

## Fluxo

```
self_edit_begin(title, summary)          → checkpoint_id + snapshot
read/write/edit_file (workspace="self")  → alterações no código da Aya
self_edit_validate()                     → { ok, steps: [typecheck, build, pytest] }
self_edit_publish()   (só se ok)         → rebuild + commit/tag; backend pede restart
self_edit_rollback(checkpoint_id)        → restaura o snapshot; nada é publicado
```

- `workspace="self"` nas ferramentas de arquivo aponta para `config.repo_root`.
- `self_edit_begin` é obrigatório antes de editar: sem checkpoint, `publish` recusa.
- `self_edit_publish` recusa se a validação não passou ou se tocar arquivo protegido
  sem `summary` iniciando com `[force]` (após confirmação explícita do usuário).
- A interface avisa: mudanças em `backend/` só entram em vigor após reiniciar o
  servidor; mudanças em `frontend/` já foram buildadas — basta recarregar a página.

## Regras de layout (para não quebrar a identidade)

- Só tokens de `src/styles/theme.css`; só primitivos de `base.css`/`AppShell.css`.
- Nunca cores hard-coded, nunca novas fontes remotas, nunca dependências novas.
- Preservar `SplitPane`, `AppShell`, breakpoints mobile e `prefers-reduced-motion`.
- Toda string visível usa `t('ns:key')` (i18n) — sem texto solto em componentes.

## API (além das ferramentas do agente)

`GET /api/selfedit/status`, `POST /api/selfedit/{begin,validate,publish,rollback}`.
O painel mostra checkpoints, arquivos alterados, resultado da validação e botão de
rollback.

## Instância vs. fonte

Este contrato descreve o repositório. A instância em execução carrega o código que foi
iniciado; publicar edições de backend exige `aya serve` reiniciado (ou `--reload` em
desenvolvimento). O frontend publicado é rebuildado no publish.

## Testes

`backend/tests/test_selfedit.py`: checkpoint/rollback sem git, publish bloqueado sem
validação, validação falhando por teste, arquivo protegido exigindo `[force]`.
