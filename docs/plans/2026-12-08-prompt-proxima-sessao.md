# Prompt — próxima sessão (handoff de 2026-12-08)

> Cole este arquivo (ou o bloco abaixo) como primeira mensagem da próxima
> sessão. Ele é auto-suficiente: estado verificado, o que está aberto e o que
> NÃO se reabre. Números escritos à mão envelhecem — meça antes de agir.

---

## Prompt

Você continua o trabalho nos dois repos da Aya:

- **Motor:** `~/GitHub/Aya` (pacote `aya-assistant`) — mecanismo genérico.
- **Perfil:** `~/GitHub/aya-perfil` (pacote `aya_personal`) — dado e configuração.

### Estado verificado em 2026-12-08

**Branch `refatoracao-m3`, sincronizado com `origin`. Commit de topo `d29efa6`.**

```
d29efa6 feat(rag): --raiz leva o indice para outro repo (o perfil usa o mesmo script)
5b2a665 docs(plano): corrige a frase do sintoma de drift (2026-12-07 test x lint)
41d4ea5 docs(plano): T2 por arquivo, nao "mover os grandes inteiros"
90ee587 docs(plano): T2 antes de M4 — medicao de 2026-12-08
9a604c9 feat(rag): docs entram no indice e o ranking passa a olhar onde casou
307ba53 feat(rag): indice de simbolos Python para agents (scripts/rag.py)
df3a2b0 feat(motor): rotina, automacao e skill aceitam funcao declarada pelo perfil
```

- **PR #3** (`https://github.com/talitadeoa/Aya/pull/3`) está **aberto** e cobre
  o branch inteiro: M3 (`df3a2b0`) + RAG (`307ba53`, `9a604c9`, `d29efa6`) +
  docs do plano (`90ee587`, `41d4ea5`, `5b2a665`). A descrição do PR pode estar
  desatualizada quanto aos commits RAG — confira antes de mexer.
- **Verificação:** 503 testes, `ruff`/`mypy`/`camadas`/`tamanho` verdes na
  última rodada.
- **Árvore suja de outra sessão:** `aya/controller/contract.py`,
  `aya/controller/initiative.py` e alguns testes têm mudanças não commitadas
  do trabalho de T2/refatoração. **Não reverta nem commite isso sem perguntar** —
  é trabalho em andamento de outra sessão.

### O que foi entregue nesta linha (RAG)

`scripts/rag.py` é o índice de desenvolvimento para agents, documentado no
`AGENTS.md`:

- chunk por símbolo via AST (assinatura + corpo + docstring do módulo);
- chunk por seção de Markdown (`AGENTS.md`, `README.md`, `docs/`);
- busca FTS5 com **AND** primeiro (OR como reserva), tier por cobertura
  (metade dos termos no título/nome → topo) e `bm25` dentro do tier;
- incremental por hash; banco em `<raiz>/.aya/rag.db` (gitignored);
- `--raiz ~/GitHub/aya-perfil` indexa o perfil sem cópia (44 código / 31
  testes / 42 docs medidos).

```bash
.venv/bin/python scripts/rag.py indexar            # ~0,3 s incremental
.venv/bin/python scripts/rag.py buscar "claim_meta"
.venv/bin/python scripts/rag.py buscar "doutrina" --tipo doc
.venv/bin/python scripts/rag.py --raiz ~/GitHub/aya-perfil buscar "career score"
```

Testes em `tests/test_rag.py` (8). Use o índice antes de varrer por `grep`.

### O que está aberto (decidido pelo usuário, não reabra)

1. **Hook de auto-indexação — bloqueado por permissão.** O classificador de
   permissões negou criar `.claude/settings.json` com hook `Stop` (automação
   persistente sem pedido explícito). O snippet está pronto no histórico da
   sessão; a decisão é do usuário (colar em `/hooks` ou autorizar a escrita).
   Sem o hook, rode `indexar` manualmente — 0,3 s.
2. **Separar o RAG do PR #3 — não decidido.** Hoje os 3 commits RAG estão
   empilhados no branch do M3. A separação seria um branch `rag-indice` com
   cherry-pick dos 3 (são commits no topo; limpo). Só faça com o usuário pedindo.

### Próximo trabalho de mecanismo — a ordem medida

O plano vivo é `docs/plans/2026-12-07-refatoracao-organizacao.md`, seção
**3.0-bis (revisão de 2026-12-08)**. A ordem decidida é:

```
M3 (entregue) -> T2 (devolver ~4.000 linhas de teste ao motor)
  -> M5 (scorer, 968) -> M6 (foco, 247) -> M4 (provider, 727)
```

**T2 é o próximo.** Não move arquivo inteiro — a tabela por arquivo está em
3.0-bis e já foi corrigida depois de medir `test_orchestrator.py`:

- `test_config.py`, `test_serve_web.py`, `test_control_*`: **movem inteiros**;
- `test_control_automations.py` e `test_automation_builder.py`: movem com
  adaptação (`ajustar`/`briefing_config` → literais do TOML);
- `test_orchestrator.py`: **só a parte genérica**; career/briefing/Watchlist/
  TaskStore ficam no perfil;
- `test_scheduler.py`: **fica** (é o caminho "perfil instalado").

O motor precisa ganhar uma fixture `ajustar` (~15 linhas; `MODELOS[nome]` não
existe lá — trocar por `cfg.extras[nome] = {**atual, **campos}` validado pelo
modelo da seção) e `AYA_PROFILE` apontando para `tests.perfil_de_teste` nos
arquivos que exercitam o perfil.

Critério de aceite: `grep -L aya_personal tests/test_*.py` no perfil devolve
vazio ou cada arquivo tem motivo escrito; o `test` do motor roda os arquivos
devolvidos **com e sem** `aya_personal` instalado.

### Regras da casa

- **Verificação uma vez, no fim:** `pytest`, `ruff check aya tests`, `mypy`,
  `scripts/checar_tamanho.py`, `scripts/checar_camadas.py`.
- Comentários em ASCII sem acento; UI, mensagens e testes em português.
- Doc viaja junto: mudança estrutural corrige `AGENTS.md` na mesma mudança.
- Não criar mixin novo no perfil; o gancho que falta é conserto no motor.
- Pergunte antes de commitar trabalho que não é seu (a árvore tem mudanças de
  outra sessão).
