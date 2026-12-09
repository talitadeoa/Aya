"""Template TOML escrito a mao (`aya config --init`).

Os comentarios sao o valor deste arquivo: um dump do `model_json_schema()`
perderia as explicacoes. Mantenha aqui, e nao no modelo.
"""

from __future__ import annotations

from pathlib import Path

from aya.config.core import Config

_DEFAULT_CONFIG_TEMPLATE = """\
# Configuracao da Aya. Segredos NAO devem ficar aqui: use ~/.config/aya/.env

[agent]
# Trocar de provedor: rode /modelo (lista ao vivo + escolha numerada).
# Presets: commandcode | deepseek | openai | openrouter | ollama | anthropic |
#          opencode | groq | mistral | xai | custom (qualquer um com base_url)
# Atalhos do /modelo: cc = Command Code, ds = DeepSeek direta, glm, turbo.
provider = "commandcode"
model = "deepseek/deepseek-v4.1-flash"
# Vazio = endpoint padrao do provider.
base_url = ""
# Diretorio de trabalho (vazio = diretorio atual).
directory = ""
max_tokens = 4096
temperature = 0.3
# Teto de passos por turno; 0 = sem teto (o turno termina quando o modelo
# responde). Com teto, o estouro devolve o trabalho ja feito.
max_steps = 0
resume_session = true
# Sem teto de duracao do turno (0 = sem limite; Ctrl+C continua parando).
request_timeout = 0.0
# Auto-aprovar ferramentas (perigoso; padrao false).
auto_approve = false
tools = true
allow_outside_project = true
# Modelo pequeno para pedidos curtos (vazio = sempre o principal).
# Vale so dentro do provedor atual: id de outro provedor e descartado.
fast_model = "deepseek/deepseek-v4.1-flash-fast"
# Quanto o modelo pensa antes de responder: "" (padrao do provedor) | off |
# leve | medio | alto. Vale no proximo turno; provedor que nao conhece o
# parametro ignora (o pedido continua valido, so sem raciocinio extra).
thinking = ""
# Cacheia o prefixo estavel do prompt (persona + preferencias).
cache_prompt = true
# Depois disso o historico antigo vira um resumo compacto.
max_history_messages = 20
max_history_chars = 24000
summary_chars = 1200
# Mede tokens por turno (e mostra no /status).
usage = true
# Resultado de ferramenta no historico (o turno atual ve tudo; 0 = sem teto).
tool_result_chars = 4000
# Resumo do historico: local (extrativo) | llm (semantico, com fallback local).
history_summary = "local"
# Modelo do resumo (vazio = modelo principal).
history_summary_model = ""
# A chave da API NAO fica aqui: use AYA_AGENT_API_KEY em ~/.config/aya/.env

[stt]
model = "small"
language = "pt"
device = "cpu"
compute_type = "int8"
beam_size = 1
vad_filter = true
confirm_transcript = false      # envia a transcricao direto, sem pedir correcao
partial_transcription = true    # legendas parciais enquanto fala
partial_interval_seconds = 1.5
partial_window_seconds = 10.0

[tts]
enabled = true
provider = "edge"          # edge | say | none
edge_voice = "pt-BR-FranciscaNeural"
say_voice = "Luciana"
rate = "+0%"
max_chars = 1200
sentence_pause_ms = 120      # pausa extra entre frases (0 = nenhuma)

[audiobook]
enabled = true
inbox = ""                 # vazio => <data_dir>/audiobooks/inbox (coloque PDFs aqui)
outbox = ""                # vazio => <data_dir>/audiobooks/outbox (MP3 pronto)
tmp = ""                   # vazio => <data_dir>/audiobooks/tmp
voice = "pt-BR-ThalitaNeural"
rate = "-4%"
pitch = "+0Hz"
sentence_pause_ms = 220
chunk_chars = 3500
watch_minutes = 0.0        # >0 = checa a pasta de entrada sozinho (ex.: 5)
notify = true              # avisa no Telegram quando fica pronto
resume = true

[audio]
sample_rate = 16000
channels = 1
silence_ms = 5000               # pausa de 5s encerra a fala
min_speech_ms = 250
preroll_ms = 300
max_seconds = 0.0               # 0 = sem limite para uma fala
vad_threshold = 0.5             # probabilidade minima do Silero para contar fala
speech_threshold_db = -42.0     # reserva: limiar de RMS se faltar onnxruntime
input_device = ""
continuous = true               # microfone aberto; fala -> executa -> volta a ouvir
auto_mute_seconds = 30          # silencio que desliga o microfone (0 = nunca)

[secondbrain]
path = "~/SecondBrain"
# Embeddings para busca por sentido e para o sonho. Vazio = desligado.
embed_model = ""            # ex.: text-embedding-3-small | nomic-embed-text
embed_base_url = "https://api.openai.com/v1"
context_results = 2            # 2-3 trechos curtos bastam
context_chars = 480            # por trecho
context_max_chars = 1200       # teto do bloco inteiro
index_db = ""
auto_context = true
confirm_create = false          # criar nota nao pergunta (aditivo)
require_confirmation = true     # editar/excluir ainda pergunta
reindex_on_start = false        # ligue para reindexar a cada inicio
backup_before_write = true
default_folder = "Inbox"
preferences_file = ""          # vazio => <secondbrain.path>/preferences.md

[skills]
# Skills que a Aya aprende na conversa ("guarde isso como skill"). Um .md por
# skill, com o procedimento completo; o catalogo curto entra no prompt.
# Nao confundir com as skills do codigo no painel (Control Center).
enabled = true
# Pasta das skills. Vazio => <dados>/skills (~/.local/share/aya/skills).
dir = ""
catalog_max = 40              # skills listadas no prompt (0 = nenhuma)

[mcp]
# Servidores MCP (Model Context Protocol) que a Aya pode chamar. Desligado por
# padrao: nada sobe enquanto `enabled = false`. As tools de cada servidor viram
# ferramentas do agente com o nome do servidor como prefixo
# (`agenda_agenda_today`). Ver docs/mcp.md.
enabled = false
# Teto do handshake (spawn + initialize + tools/list), em segundos.
startup_timeout = 20.0

# [[mcp.servers]]
# name = "agenda"                    # vira prefixo das ferramentas
# command = "node"                   # executavel; nao e shell
# args = ["mcp/server.js"]
# cwd = "/caminho/do/servidor"       # o .env do servidor e lido daqui
# env = { AGENDA_READ_ONLY = "false" }   # aceita ${VAR} do ambiente
# timeout = 60.0                     # tempo maximo de uma chamada
# prefix = ""                        # vazio => nome do servidor

[interface]
show_banner = true
speak_tool_activity = false
steering = true
concise = true
# Humor da persona: off | leve | medio | alto (alto = brinca e conta piadas).
humor = "medio"
show_reasoning = true
show_diffs = true
show_metas_on_start = true
dashboard_collapsed = true   # metas e lua começam recolhidos
ui = "textual"             # textual (padrão) | terminal
selection_mode = false     # true = seleção de texto ligada: arraste destaca e copia
fast = false               # modo rápido: sem busca automática, respostas curtas
fast_smalltalk = true      # saudações respondem na hora, sem chamar o modelo
chinese_echo = false       # mostra chinês + pinyin de cada mensagem
echo_language = "zh"       # idioma do eco: zh | en | fr
markdown_render = true     # respostas em Markdown (títulos, ênfase, código)
# Modo inicial. O nucleo traz "assistente"; outros modos voce declara em
# `personas` abaixo (ou o perfil publica em Capability.personas).
default_mode = "assistente"
user_name = ""               # seu nome no prompt, no histórico e nos cards (vazio = "você")
# Personas escritas aqui (somam-se a `assistente`, do nucleo). Item:
# { key, name, summary, directive }. Ex.:
# personas = [
#   { key = "pesquisadora", name = "Pesquisadora", summary = "pesquisa e escrita",
#     directive = "Ajude com pesquisa, fichamento e metodologia." },
# ]
personas = []
# Sinonimos falados: [{ alias = "academica", key = "pesquisadora" }].
persona_aliases = []

[whatsapp]
enabled = false
phone_number_id = ""
recipient = ""
api_version = "v21.0"
webhook_host = "127.0.0.1"
webhook_port = 8765
# access_token e verify_token vão apenas no .env/ambiente.

[browser]
enabled = true
profile_dir = ""          # vazio => <data_dir>/browser
headless = true
timeout_ms = 30000

[pi]
enabled = false           # liga a ferramenta `pi` (delega codigo ao harness)
binary = ""               # vazio => pi do PATH ou ~/.pi/agent/bin/pi
workspace = "~/pr-workspace"  # clone de trabalho do pi (nunca o repo do deploy)
protect = ["~/aya"]      # fora do alcance: o deploy reseta esse clone
model = ""               # ex.: commandcode/deepseek/deepseek-v4.1-flash
timeout = 900.0
max_output_chars = 12000
extra_args = []

[secrets]
# Cofre de credenciais de terceiros (GitHub, Google, X): um arquivo por
# servico, lido sob demanda pela ferramenta que precisa. Fora do .env de
# proposito -- o .env e o EnvironmentFile do `aya serve`, e o bash/pi herdam
# o ambiente inteiro do processo.
# Nada e exportado: `open_service("github").get("GH_TOKEN")` le do disco.
enabled = true
dir = ""                    # vazio => ~/.config/aya/secrets

[telegram]
enabled = false
allowed_chat_id = ""
api_base_url = "https://api.telegram.org"
poll_timeout = 25
voice_replies = false
auto_approve = false      # true = aprova as ferramentas no chat autorizado
shell_access = false      # true = libera write/edit/bash no chat (evite)
show_reasoning = false    # mostra o raciocinio no chat (/pensando on|off)
# bot_token vai apenas no .env/ambiente.

[memory]
# Consolida o dia em uma nota de memoria no Second Brain.
enabled = true
at = "23:00"
on_exit = true
use_llm = true
folder = "Memoria"
# Sonho noturno: quando ociosa de madrugada, cruza o dia com memorias antigas.
dream_enabled = true
dream_at = "02:00"          # janela noturna: pode virar a meia-noite
dream_until = "08:00"
dream_folder = "Sonhos"     # pasta propria, fora do diario consolidado
dream_notify = true         # avisa no dia seguinte (uma linha)
dream_notify_at = "08:00"
retry_minutes = 10.0        # espaco entre tentativas se o aviso falhar

# ---------------------------------------------------------------------------
# Perfil pessoal (opcional)
# ---------------------------------------------------------------------------
# O nucleo da Aya e generico: nao conhece schema de banco, rotina, persona
# nem vocabulario de ninguem. Tudo isso vem do "perfil", um pacote Python
# importavel que traz o `profile.toml` com as secoes dele (ver docs/perfil.md).
#
# O Aya carrega o perfil no boot; secoes que o nucleo nao conhece chegam em
# `config.extras` e o proprio perfil as interpreta. `aya profile` mostra,
# importa e exporta.
#
# [profile]
# enabled = true
# dir = ""       # vazio: AYA_PROFILE_DIR ou ~/.config/aya/profile
# package = ""   # vazio: AYA_PROFILE ou "aya_personal" (ausente no repo
#                # publico => nucleo puro, sem nenhuma capacidade extra)

[proactive]
enabled = true
startup_greeting = true
greeting_via_llm = false   # true = saudação personalizada pelo modelo (mais lenta)
idle_checkin = true
idle_minutes = 45.0
min_interval_minutes = 60.0
daily_max = 4
quiet_hours = "23:00-08:00"
check_interval_seconds = 30.0
reminders = true
# Atraso a partir do qual o lembrete e perdido e entra no resumo (horas).
reminder_grace_hours = 3.0

[serve]
# `aya serve`: um processo processa e guarda tudo; as telas so desenham.
enabled = false
host = "127.0.0.1"    # loopback; para o tailnet use o IP 100.x e allow_remote
port = 8787
# Segredo: apenas no .env (AYA_SERVE_TOKEN). Sem token nao escuta na rede.
allow_remote = false
telegram = true       # sobe o poller do Telegram junto (um processo so)
# Id desta maquina em <data_dir>/instances.json (ex.: "mini"). Vazio = casar
# pelo endereco pelo qual a pagina foi aberta.
instance_id = ""
# De onde vem o audio do modo voz: "browser" (o navegador grava e envia WAV)
# ou "server" (o microfone do proprio motor). Editavel em /control.
voice_source = "browser"
# Control Center (/control) usa AYA_CONTROL_TOKEN no .env, NAO este token:
# o token do chat nao administra credenciais. Sem ele o painel fica off.
"""


def write_default_config(path: Path | None = None, force: bool = False) -> Path:
    target = path or Config.default_config_path()
    target = Path(target).expanduser()
    if target.exists() and not force:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_DEFAULT_CONFIG_TEMPLATE, encoding="utf-8")
    return target
