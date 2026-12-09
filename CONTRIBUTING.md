# Desenvolvimento em 10 minutos

Este é o "comece aqui" para quem vai mexer no código. O manual de uso é o
[`README.md`](README.md); o manual do **agente** (humano ou IA) é o
[`AGENTS.md`](AGENTS.md) — doutrina, mapa dos módulos, invariantes e
armadilhas. Índice da doc: [`docs/README.md`](docs/README.md).

## O que é a Aya, em 5 linhas

Assistente pessoal local em Python 3.12: fala e ouve em pt-BR, roda um loop de
agente próprio com ferramentas, guarda memória em SQLite + Second Brain em
Markdown e é proativa (lembretes, briefing, consolidação diária, sonho).

O desenho que importa: **motor genérico** (este repo, pacote `aya-assistant`)
e **perfil** (outro repo, pacote `aya_personal`: Agenda, estudos, carteira,
vagas, vocabulário). O motor **nunca** importa o perfil; o perfil publica
`Capability` e o motor compõe. Sem perfil, o app sobe inteiro e genérico.

## Os três comandos

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"

# a verificação é exatamente esta (é o que o CI roda):
.venv/bin/python -m pytest -q
.venv/bin/ruff check aya tests
.venv/bin/mypy

# guardas de forma (também no CI)
.venv/bin/python scripts/checar_tamanho.py
.venv/bin/python scripts/checar_camadas.py
```

Rode a suíte **uma vez, no fim** da mudança — não a cada edição. Para achar
coisa no repo sem varrer por grep:

```bash
.venv/bin/python scripts/rag.py indexar
.venv/bin/python scripts/rag.py buscar "memoria" --tipo doc
```

## Onde cada coisa mora

| Quero… | Vá para |
|---|---|
| o mapa do código, invariantes e armadilhas | [`AGENTS.md`](AGENTS.md) |
| o turno: UI → orquestrador → agente | `aya/controller/`, `aya/agent/runtime.py` |
| telas web | `aya/serve/static/` (`pendencias.js` é o exemplo de tela do núcleo) |
| rotas HTTP | `aya/serve/rotas/` (tabela; rota nova entra por lá) |
| config e env | `aya/config/`, `aya/config/env.py`, `.env.example` |
| o que o perfil pode declarar | `aya/capabilities.py` e [`docs/perfil.md`](docs/perfil.md) |
| plano de refatoração (fases F0–F7) | [`docs/refatoracao.md`](docs/refatoracao.md) |

## O par de repos

- **Motor (este):** `aya-assistant`, publicado, sem nome de ninguém.
- **Perfil:** `aya_personal` — depende de `aya-assistant` e declara o entry
  point `aya.profiles`. Para trabalhar nos dois ao mesmo tempo, instale o motor
  em modo editável no venv do perfil (`uv pip install -e ../Aya -e .`).

## Regras que poupam review

- UI, mensagens e testes em **português**; comentários em ASCII sem acento.
- `write`, `edit` e `bash` pedem aprovação: permissão é a fronteira de
  segurança, não conveniência.
- Segredo só em `.env`/ambiente, nunca no TOML.
- Um único processo escritor do `aya.db` (e um único poller do Telegram).
- Mudança estrutural corrige a doc **na mesma mudança** (`tests/test_docs.py`
  falha se o `AGENTS.md` citar caminho inexistente).

Antes de abrir PR, confira o checklist em
[`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md).
