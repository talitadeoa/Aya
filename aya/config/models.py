"""Constantes e sub-configs pydantic (`[agent]`, `[serve]`, `[audio]`, ...).

A classe `Config` (que junta tudo, resolve paths e le o TOML) fica em
`core.py`, para nenhum arquivo deste pacote passar de ~500 linhas.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

APP_NAME = "aya"
_LEGACY_PREFIX = "ZAYA_"
_ENV_PREFIX = f"{APP_NAME.upper()}_"

# Idiomas do eco (traducao embaixo de cada mensagem): chines, ingles e frances.
# A chave e o codigo ISO usado na tela e no prompt do tradutor; o rotulo e o
# que aparece no dialog "idiomas" do web e na linha do eco.
ECHO_LANGUAGES: tuple[str, ...] = ("zh", "en", "fr")
ECHO_LABELS: dict[str, str] = {"zh": "中文", "en": "English", "fr": "Français"}
# Nome em portugues (avisos e status da TUI).
ECHO_NAMES: dict[str, str] = {"zh": "chinês", "en": "inglês", "fr": "francês"}

# Niveis de raciocinio do modelo (`agent.thinking`), do mais barato ao mais
# caro. A chave e o que fica no TOML e a tela mostra o rotulo. "" (vazio) = o
# padrao do provedor, sem mandar parametro nenhum.
THINKING_LEVELS: tuple[str, ...] = ("off", "leve", "medio", "alto")
THINKING_LABELS: dict[str, str] = {
    "off": "sem raciocinio",
    "leve": "leve",
    "medio": "médio",
    "alto": "alto",
}

def normalizar_thinking(valor: str | None) -> str:
    """Nivel de raciocinio valido (``""`` = padrao do provedor).

    Valor desconhecido vira ``""`` em vez de estourar: config antiga ou feita a
    mao nao pode impedir o app de abrir. Quem escreve pelo painel valida antes.
    """
    chave = str(valor or "").strip().lower()
    return chave if chave in THINKING_LEVELS else ""

class AgentConfig(BaseModel):
    """Motor proprio da Aya: provedor, modelo e ferramentas."""

    model_config = ConfigDict(extra="ignore")

    # Presets: commandcode | deepseek | openai | openrouter | ollama | anthropic
    # | opencode | groq | mistral | xai | custom. `/modelo cc` = Command Code,
    # `/modelo ds` = DeepSeek direta (V4.1 Flash).
    provider: str = "commandcode"
    model: str = "deepseek/deepseek-v4.1-flash"
    # Vazio => usa o endpoint padrao do provider.
    base_url: str = ""
    # Segredo: prefira AYA_AGENT_API_KEY no ambiente/.env.
    api_key: str = ""
    # Diretorio em que o agente trabalha (vazio = diretorio atual).
    directory: str = ""
    max_tokens: int = 4096
    temperature: float | None = 0.3
    # Teto de passos (requisicoes + ferramentas) por turno. 0 = sem teto:
    # o turno segue ate o modelo responder. Com teto, o estouro devolve o
    # trabalho ja feito em vez de derrubar a resposta.
    max_steps: int = 0
    resume_session: bool = True
    # Teto de duracao de um turno em segundos. 0 = sem teto: o turno vai
    # ate acabar (o `stall_timeout` continua vigiando travamento).
    request_timeout: float = 0.0
    # Sem nenhum evento nesse tempo (e ainda em execucao) => considera travado.
    stall_timeout: float = 90.0
    auto_approve: bool = False
    # Ferramentas de leitura e escrita no computador.
    tools: bool = True
    allow_outside_project: bool = True
    # Modelo pequeno para pedidos curtos (vazio = sempre o modelo principal).
    # Vale so dentro do provedor atual: id de outro provedor e descartado.
    fast_model: str = "deepseek/deepseek-v4.1-flash-fast"
    # Quanto o modelo deve "pensar" antes de responder: off | leve | medio |
    # alto (vazio = o padrao do provedor). Traduzido em `reasoning_effort`
    # (OpenAI/Command Code/gateways) ou `thinking.budget_tokens` (Anthropic).
    # Provedor que nao conhece o parametro simplesmente nao recebe nada: o
    # pedido continua valido, so nao ha raciocinio extra.
    thinking: str = ""
    # Marca o prefixo estavel do prompt para cache (Anthropic).
    cache_prompt: bool = True
    # Depois desse numero de mensagens, o historico antigo vira um resumo.
    max_history_messages: int = 20
    # Teto de caracteres do historico que vai ao modelo (0 = sem teto).
    max_history_chars: int = 24000
    summary_chars: int = 1200
    # Medir tokens por turno (usa stream_options em APIs compativeis).
    usage: bool = True
    # Teto de caracteres de um resultado de ferramenta guardado no historico.
    # 0 = sem teto. O modelo ve o resultado inteiro no turno atual.
    tool_result_chars: int = 4000
    # Como resumir o historico antigo: local (extrativo) ou llm (semantico).
    # O modo llm cai automaticamente no local se a chamada falhar.
    history_summary: str = "local"
    # Modelo do resumo (vazio = modelo principal).
    history_summary_model: str = ""
    # Cadeia curta de fallback: usada SO quando o provedor recusa a credencial
    # (401/402/403, ex.: sem saldo). Nao e retry de rede. Cada item e
    # ``provider/model``; o modelo ativo no config nao muda.
    fallback_models: list[str] = Field(default_factory=list)

    def model_slug(self) -> str:
        return f"{self.provider}/{self.model}"

    def apply_model(self, provider: str, model: str) -> None:
        """Aponta a configuracao para outro modelo (vale no proximo turno)."""
        self.provider = provider.strip()
        self.model = model.strip()


class STTConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str = "small"
    language: str = "pt"
    device: str = "cpu"
    compute_type: str = "int8"
    beam_size: int = 1
    vad_filter: bool = True
    # Se false, a transcricao e enviada direto, sem pedir correcao.
    confirm_transcript: bool = False
    # Legendas parciais enquanto a pessoa fala (transcricao final continua completa).
    partial_transcription: bool = True
    partial_interval_seconds: float = 1.5
    partial_window_seconds: float = 10.0


class TTSConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    provider: str = "edge"  # edge | say | none
    edge_voice: str = "pt-BR-FranciscaNeural"
    say_voice: str = "Luciana"
    rate: str = "+0%"
    max_chars: int = 1200
    # Pausa extra entre frases (ms). 0 = sem pausa adicional.
    sentence_pause_ms: int = 120


class AudioConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sample_rate: int = 16000
    channels: int = 1
    # Silencio necessario para encerrar uma fala (5s = pausa confortavel).
    silence_ms: int = 5000
    min_speech_ms: int = 250
    preroll_ms: int = 300
    # 0 = sem limite de duracao para uma fala.
    max_seconds: float = 0.0
    # Probabilidade do Silero VAD acima da qual o bloco conta como fala.
    # So vale quando o onnxruntime esta disponivel (o normal).
    vad_threshold: float = 0.5
    # Reserva sem Silero: limiar de RMS em dB.
    speech_threshold_db: float = -42.0
    input_device: str = ""
    # Escuta continua: microfone aberto, fala -> executa -> responde -> volta a ouvir.
    continuous: bool = True
    # Depois desse tempo sem fala, desliga o microfone (0 = nunca).
    auto_mute_seconds: float = 30.0


class SecondBrainConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str = "~/SecondBrain"
    index_db: str = ""
    auto_context: bool = True
    # 2 a 3 trechos curtos bastam: mais que isso infla o prompt sem ganho.
    context_results: int = 2
    # Limite de caracteres por nota injetada no contexto.
    context_chars: int = 480
    # Teto total do bloco de contexto recuperado.
    context_max_chars: int = 1200
    # Criar nota e aditivo: por padrao nao pergunta (mais rapido).
    confirm_create: bool = False
    # Editar/excluir sao destrutivos: por padrao continuam exigindo confirmacao.
    require_confirmation: bool = True
    # Reindexar a cada inicio pode custar caro em bases grandes.
    reindex_on_start: bool = False
    backup_before_write: bool = True
    default_folder: str = "Inbox"
    # Embeddings: vazio = desligado, a busca segue lexical (padrao).
    # Ex.: "text-embedding-3-small" (OpenAI) ou "nomic-embed-text" (Ollama).
    embed_model: str = ""
    embed_base_url: str = "https://api.openai.com/v1"
    # A chave vai no .env como AYA_SB_EMBED_API_KEY, nunca no TOML.
    embed_api_key: str = ""
    # Cosseno minimo para considerar que "ressoa". Depende do modelo: medido
    # com paraphrase-multilingual no mini, relacionado ~0.40-0.60 e sem
    # relacao ~0.08-0.37. Ajuste se trocar de modelo de embedding.
    embed_min_score: float = 0.35
    # CPU (mini PC) demora: lote pequeno e timeout folgado evitam timeouts.
    embed_batch_size: int = 8
    embed_timeout: float = 120.0
    # Vazio => <secondbrain.path>/preferences.md
    preferences_file: str = ""
    exclude: list[str] = Field(
        default_factory=lambda: [".obsidian", ".git", ".trash", ".aya", "node_modules"]
    )


class InterfaceConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    show_banner: bool = True
    speak_tool_activity: bool = False
    steering: bool = True
    # Pede respostas diretas ao agente, reduzindo exploracao desnecessaria.
    concise: bool = True
    # Nivel de humor da persona: off | leve | medio | alto.
    humor: str = "medio"
    # Mostrar raciocinio e diffs das ferramentas no terminal.
    show_reasoning: bool = True
    show_diffs: bool = True
    # Mostrar o painel de metas ao iniciar.
    show_metas_on_start: bool = True
    # Painéis de metas e lua começam recolhidos (F5 continua ocultando).
    dashboard_collapsed: bool = True
    # Interface: terminal (padrão) ou textual.
    ui: str = "textual"
    # Selecao de texto ligada ao abrir: arrastar destaca e copia (F4 alterna).
    selection_mode: bool = False
    # Modo rápido: sem busca automática e respostas mais curtas.
    fast: bool = False
    # Saudações/small talk respondem na hora, sem chamar o modelo.
    fast_smalltalk: bool = True
    # Eco em chinês (caracteres + pinyin) para cada mensagem.
    chinese_echo: bool = False
    # Idioma do eco: zh | en | fr (vazio herda o padrao do chines). A tela
    # escolhe em `POST /language`; o TOML guarda a escolha.
    echo_language: str = "zh"
    # Respostas renderizadas como Markdown (títulos, ênfase, código).
    markdown_render: bool = True
    # Modo inicial. O nucleo so tem `assistente`; outros modos sao texto de
    # prompt e chegam por `personas` abaixo ou por ``Capability.personas`` do
    # perfil. Nome invalido nao avisa: ``resolve_mode`` cai no default.
    default_mode: str = "assistente"
    # Nome de quem usa a Aya (aparece no prompt, no historico e nos cards).
    # Vazio = "você": o repo nao sabe o nome de ninguem.
    user_name: str = ""
    # Personas escritas na config (perfil): lista de
    # ``{key, name, summary, directive}``. Somam-se a `assistente`, do nucleo.
    personas: list[dict[str, Any]] = Field(default_factory=list)
    # Sinonimos falados: ``[{alias = "carreira", key = "trabalhadora"}]``.
    persona_aliases: list[dict[str, str]] = Field(default_factory=list)
    # Contexto extra do projeto injetado no prompt (vazio = nenhum). O repo
    # publico nao traz texto de ninguem; quem quiser, escreve o seu.
    project_context: str = ""
    # Arquivo com o mesmo conteudo de `project_context` (o perfil apoita o
    # dele e mantem o texto versionado fora do config).
    project_context_file: str = ""

    @field_validator("echo_language")
    @classmethod
    def _echo_language_valida(cls, valor: str) -> str:
        escolha = str(valor or "").strip().lower()
        if not escolha:
            return "zh"
        if escolha not in ECHO_LANGUAGES:
            raise ValueError("echo_language deve ser zh, en ou fr")
        return escolha


class MemoryConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Consolida os turnos do dia numa nota de memoria no Second Brain.
    enabled: bool = True
    # Horario local (HH:MM) em que o dia e consolidado enquanto a Aya roda.
    at: str = "23:00"
    # Ao encerrar depois desse horario, consolida o que ainda estiver pendente.
    on_exit: bool = True
    # Resumo pelo modelo; se falhar, cai no resumo local deterministico.
    use_llm: bool = True
    folder: str = "Memoria"
    # Sonho noturno: quando ociosa de madrugada, cruza a memoria do dia com
    # as memorias antigas e escreve uma nota de sonho no Second Brain.
    dream_enabled: bool = True
    dream_at: str = "02:00"
    # Fim da janela do sonho (a janela pode virar a meia-noite).
    dream_until: str = "08:00"
    # Os sonhos ficam em pasta propria, separada do diario consolidado.
    dream_folder: str = "Sonhos"
    # Notas de andaime/exemplo que nunca devem entrar no sonho: elas falam de
    # tudo e de nada, e a busca por sentido as traz para o topo sempre.
    dream_ignore: list[str] = Field(
        default_factory=lambda: ["README.md", "Inbox/Boas-vindas.md"]
    )
    # Aviso no dia seguinte: uma linha sobre o sonho, sem segunda chamada ao
    # modelo. Vai pelo canal em uso (TUI ou Telegram), fora das quiet hours.
    dream_notify: bool = True
    dream_notify_at: str = "08:00"
    # Espaco entre tentativas quando o aviso do sonho nao consegue sair.
    retry_minutes: float = 10.0
    max_turns: int = 120
    max_chars: int = 16000
    llm_timeout_seconds: float = 90.0


class ProactiveConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    startup_greeting: bool = True
    # Saudacao inicial instantanea (sem LLM). Ligue para personalizar via modelo.
    greeting_via_llm: bool = False
    idle_checkin: bool = True
    idle_minutes: float = 45.0
    min_interval_minutes: float = 60.0
    daily_max: int = 4
    quiet_hours: str = "23:00-08:00"
    check_interval_seconds: float = 30.0
    reminders: bool = True
    # Limite entre lembrete "atrasado" (toca normal) e "perdido" (sai no
    # resumo agregado, sem tocar um por um). Em horas.
    reminder_grace_hours: float = 3.0


class WhatsAppConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    phone_number_id: str = ""
    # Segredos: apenas via ambiente/.env, nunca no TOML.
    access_token: str = ""
    verify_token: str = ""
    recipient: str = ""
    api_version: str = "v21.0"
    graph_base_url: str = "https://graph.facebook.com"
    # Porta local do webhook (recebe mensagens da Meta).
    webhook_host: str = "127.0.0.1"
    webhook_port: int = 8765


class SecretsConfig(BaseModel):
    """Cofre de credenciais de terceiros (`~/.config/aya/secrets/`).

    Separado do `.env` de proposito: o `.env` e o `EnvironmentFile` do
    `aya serve`, entao o que esta la entra no ambiente do processo e o
    `bash`/`pi` herdam tudo. Aqui cada servico tem arquivo proprio, lido sob
    demanda (`aya/secrets.py`).
    """

    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    # Vazio => ~/.config/aya/secrets (AYA_SECRETS_DIR tambem vale).
    dir: str = ""


class BrowserConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    # Perfil persistente: guarda cookies/logins entre execucoes.
    profile_dir: str = ""
    headless: bool = True
    timeout_ms: int = 30000


class TelegramConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    # Segredo: apenas via ambiente/.env.
    bot_token: str = ""
    # Chat autorizado (você). Vazio => o primeiro chat que falar com o bot.
    allowed_chat_id: str = ""
    api_base_url: str = "https://api.telegram.org"
    poll_timeout: int = 25
    # Responder também com áudio (gera mp3 local e envia como áudio).
    voice_replies: bool = False
    # O Telegram não tem terminal interativo para aprovar ferramentas. Com
    # isto ligado, as ferramentas que pedem confirmação são aprovadas
    # automaticamente (exige allowed_chat_id fixado). Desligado, toda
    # ferramenta que pede confirmação é negada.
    auto_approve: bool = False
    # Shell e escrita de arquivo pelo chat remoto: opt-in explícito, e só vale
    # junto de auto_approve + allowed_chat_id. Desligado (padrão) o bot acessa
    # a Agenda pelas ferramentas agenda_* e não consegue rodar comando na
    # máquina.
    shell_access: bool = False
    # Mostra o raciocínio do modelo no chat (uma mensagem editada ao vivo).
    # Alterna no próprio chat com /pensando on|off.
    show_reasoning: bool = False


class ServeConfig(BaseModel):
    """`aya serve`: uma inteligencia, varias telas.

    O servidor e o dono unico do estado: banco, Second Brain e proatividade. Os
    clientes (`aya --remote`, web) so desenham.
    """

    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    # Loopback por padrao: nada escuta na rede sem pedido explicito.
    host: str = "127.0.0.1"
    port: int = 8787
    # Segredo: apenas via ambiente/.env (AYA_SERVE_TOKEN).
    token: str = ""
    # Segredo do Control Center: apenas via ambiente/.env (AYA_CONTROL_TOKEN).
    # Separado do token do chat de proposito — o token de conversa nao pode
    # administrar credenciais e configuracao. Sem ele, /control/api nao existe.
    control_token: str = ""
    # Bind fora do loopback (ex.: IP do tailnet) exige token. Ver allow_remote.
    allow_remote: bool = False
    # Id desta maquina em ``<data_dir>/instances.json``. Vazio = casa pelo Host
    # header (quem abriu a pagina pelo endereco da instancia ve ela como atual).
    instance_id: str = ""
    # Sobe o poller do Telegram junto do servidor (um processo so).
    telegram: bool = True
    # De onde vem o audio do modo voz do web: "browser" (o navegador grava e
    # envia WAV para `POST /voice/upload`) ou "server" (o motor grava com o
    # proprio microfone, `POST /voice/listen`). Padrao browser: o mini headless
    # normalmente nao tem microfone util. Editavel no Control Center.
    voice_source: str = "browser"

    @field_validator("voice_source")
    @classmethod
    def _voice_source_valida(cls, valor: str) -> str:
        escolha = str(valor or "").strip().lower()
        if escolha not in {"browser", "server"}:
            raise ValueError("voice_source deve ser 'browser' ou 'server'")
        return escolha

    def remote_bind_without_token(self) -> bool:
        """True = escutaria na rede sem segredo; o servidor deve recusar."""
        if self.host in {"", "127.0.0.1", "localhost", "::1"}:
            return False
        return not self.allow_remote or not self.token.strip()


class SkillsConfig(BaseModel):
    """Skills que a Aya aprende na conversa (playbooks em Markdown).

    Nao confundir com os descritores de ``aya/control/skills.py`` (o que o
    codigo ja faz, para o painel): aqui e o que a pessoa ensinou no chat e a
    Aya guardou como procedimento reutilizavel. O catalogo curto entra no
    prompt; o corpo completo, so quando a ferramenta ``ler_skill`` e chamada.
    """

    model_config = ConfigDict(extra="ignore")

    # Desligado = nenhuma ferramenta de skill e nada no prompt.
    enabled: bool = True
    # Pasta das skills. Vazio => <AYA_DATA_DIR>/skills.
    dir: str = ""
    # Quantas skills entram no catalogo do prompt (0 = nao lista nenhuma).
    # O resto continua acessivel por `ler_skill`; o catalogo e so a dica.
    catalog_max: int = 40


class ProfileConfig(BaseModel):
    """Perfil pessoal: pasta + pacote Python que instala as capacidades.

    O nucleo e generico; o perfil traz o ``profile.toml`` dele (Agenda, banco,
    rotinas, personas, vocabulario) e o pacote que interpreta essas secoes.
    Ver ``aya/capabilities.py`` e ``docs/perfil.md``.
    """

    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    # Pasta do perfil. Vazio => AYA_PROFILE_DIR ou ~/.config/aya/profile.
    dir: str = ""
    # Pacote Python importado no boot. Vazio => AYA_PROFILE ou aya_personal.
    package: str = ""
