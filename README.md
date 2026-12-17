# Aya

**Personal agent harness** — um sistema operacional pessoal de inteligência e automação.
Chat + dashboard vivo, memória em Markdown, automações determinísticas, execução de tarefas
com subagents, voz e Telegram — tudo sobre o mesmo estado.

```
Terminal ─┐
Web ──────┼── FastAPI (backend/aya) ── SQLite + Second Brain (Markdown)
Telegram ─┘         │
                    ├── Agent Runtime (loop com ferramentas)
                    ├── Model Router (efeito da tarefa → custo)
                    ├── Automations + Scheduler (cron, watch, scripts)
                    ├── Memory (FTS5) + Dreaming (02:02)
                    └── Voice (STT/TTS) + Subagents
```

## Prints

**Chat**

| Tela inicial | Conversa |
| --- | --- |
| ![Tela inicial do chat com a Aya](assets/screenshots/chat.png) | ![Conversa com resposta, plano e validação](assets/screenshots/conversation.png) |

**Dashboard**

| Visão geral | Automações |
| --- | --- |
| ![Dashboard de visão geral](assets/screenshots/overview.png) | ![Agenda semanal de automações](assets/screenshots/automations.png) |

## Requisitos

- Python 3.11+ (testado com 3.12)
- Node 20+ (apenas para o frontend)

## Rodar

```bash
# 1. backend
cd backend
python3.12 -m venv .venv
./.venv/bin/pip install -e ".[dev,voice]"   # [voice] = STT local sem chave
./.venv/bin/aya serve            # http://127.0.0.1:8888

# 2. frontend (dev)
cd frontend
npm install
npm run dev                     # http://localhost:5173 (proxy para o backend)

# ou build estático servido pelo backend:
npm run build                   # backend serve frontend/dist em /
```

Primeiro acesso: `/` abre o **onboarding** — nome, idioma, provedor, modelo, chave de API
(verificada com uma chamada gratuita) e cadastro do usuário no Second Brain.

Sem chave ainda? Use **Ollama** no onboarding (modelos locais) ou defina
`ANTHROPIC_API_KEY` no ambiente do servidor.

### Terminal

```bash
./.venv/bin/aya chat                  # mesma sessão/estado do web
./.venv/bin/aya chat --session s_...  # retomar
./.venv/bin/aya task t_... --effort high
./.venv/bin/aya dream                 # rodar a consolidação agora
./.venv/bin/aya reindex
```

## Onde fica tudo

```
data/                # AYA_DATA_DIR (padrão: ./data)
  aya.db             # SQLite (sessões, projetos, tarefas, runs, uso, skills…)
  brain/             # Second Brain em Markdown — pode virar repo Git
  skills/<name>/     # SKILL.md por skill
  workspaces/        # diretório padrão das execuções sem projeto
  key                # chave Fernet (0600) do cofre de segredos
```

## Configuração

- Tudo que é configurável vive em **Configurações** (ícone no header / botão inferior).
- Chaves de API são gravadas criptografadas (Fernet) em `data/` — nunca no frontend, logs
  ou repositório. No frontend só aparece "configurada"/"não configurada".
- Provedores: Anthropic, OpenAI, Google, OpenRouter, CommandCode, OpenCode, DeepSeek, OpenDesign e
  Ollama (local) — cada um é uma entrada em `PROVIDER_SPECS` (`llm/providers.py`).
  Modelos por slot
  (`main`, `economical`, `complex`, `subagent`, `classifier`) e fallback automático.
- Voz: STT (OpenAI Whisper / Deepgram) e TTS (OpenAI / ElevenLabs); sem chave, o
  navegador faz STT/TTS nativo.
- Telegram: token + lista de IDs autorizados; áudio em → áudio fora.

## Recursos de produto

- **Chat vivo**: streaming com plano, ferramentas e subagents visíveis; esforço por
  mensagem; tradução da resposta sob demanda; voz (STT/TTS trocáveis, silêncio
  configurável, interrupção).
- **Dashboard**: cartões de visão geral que abrem em tela cheia ao clicar no título;
  projetos colapsáveis com abas **Ativas** (executando / validando / aguardando
  aprovação) e **Próximas**; controle remoto da execução pelo celular (mesmo backend).
- **Tarefas como threads**: cada tarefa tem uma conversa (`task:<id>`) com o briefing,
  o log de execução e o chat de orientação — abra a tarefa e escreva para redirecionar.
- **Integrações MCP**: aba em Configurações com dois caminhos explícitos —
  **remoto (URL, streamable HTTP)** e **local (comando, stdio)** —, presets de um
  clique (filesystem, GitHub, fetch) e botão "Salvar e testar" que lista as
  ferramentas conectadas. Conexões preguiçosas, allowlist e resultados truncados
  mantêm o custo baixo. Ferramentas aparecem como `mcp__<servidor>__<tool>`.
  **Tudo isso também é feito por chat ou voz**: "conecta o MCP do GitHub" →
  `add_mcp_server` conecta na hora, e a aba de Integrações já aparece atualizada
  (evento `integration.updated` no WebSocket), sem recarregar a página.
- **Automações por conversa**: "todo dia às 9 me manda o resumo" vira uma
  automação real pelo próprio chat/voz (`create_automation`) e o painel reflete na
  hora. Ações: `command`, `script`, `http`, `llm`, `notify` e `mcp` (chama uma
  ferramenta MCP de forma determinística, sem gastar token).
- **Auto-design**: peça no chat/voz ("deixa o tema mais quente") e a Aya aplica via
  skill `self-design` — `design_map` → `set_theme_tokens` → valida → publica, sem ler
  folhas de estilo inteiras. Também `self_edit_*` para mudanças estruturais com
  checkpoint e rollback.
- **GitHub sync**: issues/milestones por projeto (explícito, idempotente).

## Testes

```bash
cd backend && ./.venv/bin/python -m pytest -q
```

Os testes usam o provedor `mock` (`mock:mock-1`) — nenhum token real é gasto.

## Princípios de custo

- O orquestrador é código: planejamento/roteamento não chamam modelo.
- Efeito define o modelo: `low` → econômico, `high` → principal, `xhigh` → complexo.
- Automações preferem comando/script/HTTP/MCP; o modelo entra só em `llm`/`prompt`.
- Sonhos usam um digest incremental (SQL + arquivos) no modelo econômico.
- Uso e custo por modelo/dia/tipo aparecem no painel **Uso**.
