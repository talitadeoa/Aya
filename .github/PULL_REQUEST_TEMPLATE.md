## O que muda

<!-- Uma frase: o comportamento novo ou a dívida que some. -->

## Como verificou

- [ ] `.venv/bin/python -m pytest -q`
- [ ] `.venv/bin/ruff check aya tests`
- [ ] `.venv/bin/mypy`
- [ ] `.venv/bin/python scripts/checar_tamanho.py`
- [ ] `.venv/bin/python scripts/checar_camadas.py`

## Checklist

- [ ] A mudança estrutural corrigiu a doc (`AGENTS.md` / `docs/`) na mesma
      mudança.
- [ ] Nenhum segredo no TOML (só `.env`/ambiente).
- [ ] Se a mudança toca o núcleo, o app sobe **sem perfil** (suite sem perfil
      verde).
- [ ] Se toca o perfil, o outro repo foi exercitado junto.
- [ ] Comentários em ASCII sem acento; UI, mensagens e testes em português.
