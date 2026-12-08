"""Registro de capacidades opcionais: o nucleo nao conhece dominio pessoal.

O nucleo (agente, ferramentas de arquivo/shell, memoria, voz, canais, Second
Brain, painel) roda inteiro **sem nada registrado aqui**. E exactamente isso que
o repo publico entrega, e a suite dele prova.

Tudo que depende de um backend ou rotina pessoal — Agenda, backlog, estudos,
carteira de ativos, focos, personas academicas, briefing montado sobre esses
dados — entra por um *perfil*: um pacote Python importavel que chama
``register()`` uma vez no boot.

* perfil padrao: ``aya_personal`` (existe so no repo privado);
* ``AYA_PROFILE`` troca o nome (ou desliga, com valor vazio).

``Config.load()`` chama ``ensure_loaded()``, entao CLI, ``serve``, TUI e testes
enxergam o mesmo conjunto de capacidades. Sem o pacote, nada acontece: o app
segue generico.

Nao existe entry point de empacotamento aqui de proposito: o repo privado nao
precisaria empacotar o publico como dependencia de si mesmo, ``importlib`` e
stdlib e o erro fica visivel na hora.
"""

from __future__ import annotations

import importlib
import inspect
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

# Pacote que o repo privado instala/versiona com o perfil pessoal.
# Continua sendo o default do caminho por nome; com o entry point em uso ele e'
# so' compatibilidade (sai na E8).
DEFAULT_PROFILE = "aya_personal"

# Variavel que troca (ou desliga, com "") o perfil carregado.
PROFILE_ENV = "AYA_PROFILE"

# Grupo de entry point que um perfil instalado declara no proprio pyproject:
#
#     [project.entry-points."aya.profiles"]
#     pessoal = "aya_personal"
#
# `uv pip install` basta: sem `sys.path` na mao, sem shim por symlink, sem
# `AYA_PROFILE` apontando para nome de modulo.
ENTRY_POINT_GROUP = "aya.profiles"


@dataclass(frozen=True)
class Capability:
    """Uma capacidade opcional, descrita pelo perfil que a instala.

    Tudo aqui e opcional e por referencia (``Any``) para o nucleo nao importar
    os modulos pessoais: quem chama ``register()`` e dono dos objetos.
    """

    id: str
    # Personas/modos extras (objetos com ``key``, ``name``, ``summary``,
    # ``directive``). O modo ``assistente`` e do nucleo, nunca do perfil.
    personas: tuple[Any, ...] = ()
    # Sinonimo falado -> chave da persona ("carreira" -> "trabalhadora").
    aliases: dict[str, str] = field(default_factory=dict)
    # Fabrica de ferramentas do agente: recebe o ``ToolContext`` e devolve os
    # ``Tool`` da capacidade. Chamada por ``build_tools`` quando aplicavel.
    tools: Callable[[Any], Sequence[Any]] | None = None
    # Rotulo da colecao de pendencias/projetos desta instalacao
    # ("pendências", "tarefas"...). O nucleo so' o entrega ao prompt do agente
    # (``roles``/descricao da ferramenta ``anotar_pendencia``): sem perfil nao
    # existe colecao nenhuma e nada aparece. A chave do banco/rota continua
    # sendo do perfil; aqui e' so' o nome que a pessoa le.
    pending_label: str = ""
    # Descritores do painel (``control.skills.Skill``).
    skills: tuple[Any, ...] = ()
    # Rotinas continuas (``control.routines.Routine``).
    routines: tuple[Any, ...] = ()
    # Corpo das rotinas que o perfil executa: id -> nome do metodo no mixin.
    # O laco do nucleo so percorre o registry e resolve por aqui.
    routine_handlers: dict[str, str] = field(default_factory=dict)
    # Relogios internos que o "rodar agora" da tela precisa zerar.
    routine_clocks: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # Agenda declarada (``control.automations.Automation``): recebe o ``Config``.
    automations: Callable[[Any], Sequence[Any]] | None = None
    # Corpos declarativos das automacoes do perfil: id -> fábrica
    # ``(cfg) -> BriefingSpec``. O motor executa (reserva, janela, enviar e
    # registrar o run); o perfil só declara o que entra na mensagem. Sem isso,
    # cada perfil reimplementa mixin de briefing — o mecanismo é do motor.
    briefing_specs: dict[str, Callable[[Any], Any]] = field(default_factory=dict)
    # Corpos declarativos de rotinas de triagem de vagas: id -> fabrica
    # ``(cfg) -> ScoringSpec``. O motor executa (busca, filtra, pontua, guarda
    # o estado e entrega); o perfil so' declara o criterio (cargos, vocabulario,
    # filtros e pesos). Mesmo molde do briefing, sem mixin.
    scoring_specs: dict[str, Callable[[Any], Any]] = field(default_factory=dict)
    # Mixins extras do ``Orchestrator`` (compostos por ``build_orchestrator``).
    mixins: tuple[type, ...] = ()
    # Comandos de barra do perfil (``controller.command_catalog.Command`` com
    # ``handler``). Instalados no boot, aparecem no /ajuda e no web.
    commands: tuple[Any, ...] = ()
    # Telas extras do web: ``{"views": [{id, hash, title, script}]}``. O
    # ``script`` e um arquivo .js servido em ``/static/`` e importado pela
    # pagina; sem perfil, nenhuma tela extra existe.
    views: dict[str, Any] | None = None
    # Rotas HTTP do perfil (``serve.rotas.Rota``/``RotaPrefixo``). O nucleo so
    # registra no router no boot; quem sabe o assunto e' quem declarou. Sem
    # perfil, as rotas nao existem — e a resposta e' 404, nao 503.
    routes: tuple[Any, ...] = ()
    # Painel de abertura (foco/metas/lua): recebe o motor e devolve um dict de
    # texto pronto (contrato em ``aya_personal/dashboard.py``). Sem perfil,
    # nao existe painel — as interfaces nao desenham card vazio.
    dashboard: Callable[[Any], Any] | None = None
    # Subcomandos de CLI do perfil: `cli_parser` recebe o parser para
    # acrescentar os seus e `cli_commands` leva ``nome -> handler(cfg, args, ui)``
    # (o nucleo so despacha; nao conhece o assunto).
    cli_parser: Callable[[Any], None] | None = None
    cli_commands: dict[str, Callable[..., Any]] = field(default_factory=dict)
    # (`handler(cfg, args, ui)`; o nucleo chama em `asyncio.run`)
    # Papeis que o perfil declara: ``{"agenda.enabled": "agenda do dia"}``.
    # Entram no bloco adaptativo do prompt (``aya/roles.py``).
    roles: dict[str, str] = field(default_factory=dict)
    # Schema das secoes de config que o perfil interpreta: nome da secao ->
    # classe pydantic. O nucleo nao conhece nenhuma, mas o painel precisa do
    # tipo e da faixa para editar o TOML sem chutar (``control/settings.py``).
    config_models: dict[str, Any] = field(default_factory=dict)


_CAPABILITIES: dict[str, Capability] = {}
_LOADED = False
# Pacote do perfil importado no boot (``None`` = nucleo puro). Guardado para
# ``configure(cfg)`` poder chamar o gancho ``boot(cfg)`` depois, quando a
# config existir.
_PROFILE: Any = None


def register(*capabilities: Capability) -> None:
    """Registra (ou substitui, pelo id) capacidades do perfil."""
    for capability in capabilities:
        _CAPABILITIES[capability.id] = capability


def unregister(capability_id: str) -> None:
    _CAPABILITIES.pop(capability_id, None)


def clear() -> None:
    """Esvazia o registro (testes; o boot nunca chama isto)."""
    _CAPABILITIES.clear()


def capabilities() -> tuple[Capability, ...]:
    return tuple(_CAPABILITIES.values())


def get(capability_id: str) -> Capability | None:
    return _CAPABILITIES.get(capability_id)


def _root(package: str) -> str:
    return package.split(".", 1)[0]


def configure(cfg: Any) -> None:
    """Gancho de config do perfil (``boot(cfg)``), depois do ``register()``.

    O perfil e dono das secoes de dominio: ele usa a config para preencher
    ``Config.extras`` com os defaults e aplicar o ambiente. Chamado por
    ``Config.load`` **depois** de montar o `Config`; sem perfil e no-op.
    """
    arranque = getattr(_PROFILE, "boot", None) if _PROFILE is not None else None
    if callable(arranque):
        arranque(cfg)


def ensure_loaded() -> None:
    """Importa o perfil uma vez. Ausente = nucleo puro, sem erro.

    Duas portas, nesta ordem:

    1. ``AYA_PROFILE`` (nome do pacote) — override explicito. So' a variavel
       AUSENTE tenta a descoberta: ``""`` desliga o perfil e e' o que a suite
       do repo publico usa;
    2. entry point ``aya.profiles`` — o caminho normal de producao. O perfil
       declara `[project.entry-points."aya.profiles"]` e `uv pip install`
       basta; nada de `sys.path`, shim por symlink ou nome de modulo no
       ambiente (``docs/plans/2026-12-06-arquitetura-v2.md`` §3.3).
    """
    global _LOADED, _PROFILE
    if _LOADED:
        return
    _LOADED = True

    bruto = os.environ.get(PROFILE_ENV)
    if bruto is not None:
        module = _importar_por_nome(bruto.strip())
    else:
        module = _importar_por_entry_point()
        if module is None:
            # Compatibilidade com a instalacao antiga: `aya_personal` instalado
            # como pacote normal (sem entry point declarado). Ganha aviso para
            # o dono migrar e sai na E8.
            module = _importar_por_nome(DEFAULT_PROFILE)
    if module is None:
        return

    registrar = getattr(module, "register", None)
    if callable(registrar):
        registrar()
        _install_commands()
        _install_skills()
        _install_routines()
        _install_routes()

    # Guarda o pacote: `configure(cfg)` chama o gancho `boot(cfg)` quando a
    # config existir (o `cli.main` importa o perfil antes de montar o parser,
    # sem config nenhuma na mao).
    _PROFILE = module

    # Fora do pacote do perfil: um perfil pode ser so TOML (sem codigo) e
    # declarar comandos em `[interface]`. Nada a fazer aqui nesse caso.


def _importar_por_nome(package: str) -> Any | None:
    """Perfil pelo nome do modulo (override `AYA_PROFILE` ou legado)."""
    if not package:
        return None
    try:
        return importlib.import_module(package)
    except ModuleNotFoundError as exc:
        # Pacote do perfil ausente e o caso normal do repo publico. Erro de
        # import *dentro* do perfil e bug do perfil: sobe, nao pode passar
        # silencioso (seria o app rodando sem metade das capacidades).
        if str(exc.name or "") != _root(package):
            raise
        return None


def _importar_por_entry_point() -> Any | None:
    """Perfil instalado como distribuicao com entry point ``aya.profiles``.

    Devolve ``None`` quando nenhum perfil declarou o grupo (o caso do repo
    publico). Grupo com mais de um entry point e' erro do ambiente: o motor
    carrega **um** perfil, e adivinhar qual seria pior que falhar.
    """
    from importlib import metadata

    try:
        pontos = list(metadata.entry_points(group=ENTRY_POINT_GROUP))
    except Exception:  # metadata indisponivel: cai no caminho por nome
        return None
    if not pontos:
        return None
    if len(pontos) > 1:
        nomes = ", ".join(sorted(p.name for p in pontos))
        raise RuntimeError(
            f"mais de um perfil instalado para {ENTRY_POINT_GROUP}: {nomes}. "
            "Desinstale um ou escolha com AYA_PROFILE=<nome do entry point>."
        )
    ponto = pontos[0]
    try:
        carregado = ponto.load()
    except Exception:
        # Entry point quebrado e' bug do perfil: sobe, nao vira "sem perfil".
        raise
    # O entry point aponta para o **modulo** (`aya_personal:register` carrega a
    # funcao; `aya_personal` carrega o pacote). O motor quer o modulo, porque
    # le `register` e `boot` dele.
    if not inspect.ismodule(carregado):
        carregado = importlib.import_module(carregado.__module__)
    return carregado


def _install_commands() -> None:
    """Publica no catalogo os comandos do perfil (idempotente)."""
    from aya.controller import command_catalog

    if commands():
        command_catalog.register(*commands())


def _install_skills() -> None:
    """Publica no painel as skills do perfil (idempotente)."""
    from aya.control import skills as skills_mod

    if skills():
        skills_mod.register(*skills())


def _install_routines() -> None:
    """Publica no painel as rotinas do perfil (idempotente)."""
    from aya.control import routines as routines_mod
    from aya.controller import routines as handlers_mod

    if routines():
        routines_mod.register(*routines())
    for cap in _CAPABILITIES.values():
        if cap.routine_handlers:
            handlers_mod.register_handlers(cap.routine_handlers, cap.routine_clocks)


def reset_loaded() -> None:
    """Permite recarregar o perfil (testes).

    Descarregar o perfil tem de desfazer o que ele instalou no router: as
    rotas de `Capability.routes` nao sao do nucleo, e sem isto a rota de um
    perfil sobreviveria ao `clear()` (o `limpar()` do router nao e' chamado
    por ninguem no boot normal).
    """
    global _LOADED, _PROFILE
    _LOADED = False
    _PROFILE = None
    # Import tardio: `aya.serve.rotas` nao pode ser pre-requisito do boot da
    # config (o CLI carrega a config antes de saber se ha transporte).
    try:
        from aya.serve import rotas as rotas_mod

        rotas_mod.limpar()
    except ImportError:  # pragma: no cover - nucleo sem serve carregado
        pass


def _install_routes() -> None:
    """Registra no router as rotas HTTP do perfil (idempotente).

    Import tardio: `aya.serve.rotas` importa o transporte, e o boot da config
    nao pode depender de `serve` estar carregado.
    """
    if not routes():
        return
    from aya.serve import rotas as rotas_mod

    rotas_mod.registrar(*routes())


# ------------------------------------------------------------------ consultas
def commands() -> tuple[Any, ...]:
    """Comandos de barra declarados pelo perfil."""
    return tuple(c for cap in _CAPABILITIES.values() for c in cap.commands)


def personas() -> tuple[Any, ...]:
    """Personas extras do perfil, na ordem de registro."""
    return tuple(p for cap in _CAPABILITIES.values() for p in cap.personas)


def persona_aliases() -> dict[str, str]:
    """Sinonimos falados de todas as capacidades (o nucleo fica com os seus)."""
    aliases: dict[str, str] = {}
    for cap in _CAPABILITIES.values():
        aliases.update(cap.aliases)
    return aliases


def tools_for(ctx: Any) -> list[Any]:
    """Ferramentas de todas as capacidades, na ordem de registro."""
    encontradas: list[Any] = []
    for cap in _CAPABILITIES.values():
        if cap.tools is None:
            continue
        try:
            encontradas.extend(cap.tools(ctx))
        except Exception:  # capacidade quebrada nao derruba o nucleo
            # Uma capacidade sem configuracao nao pode impedir o agente de
            # subir; o painel mostra o erro da skill correspondente.
            import logging

            logging.getLogger("aya.capabilities").warning(
                "capacidade %s falhou ao montar ferramentas", cap.id, exc_info=True
            )
    return encontradas


def skills() -> tuple[Any, ...]:
    return tuple(s for cap in _CAPABILITIES.values() for s in cap.skills)


def routines() -> tuple[Any, ...]:
    return tuple(r for cap in _CAPABILITIES.values() for r in cap.routines)


def automations(cfg: Any) -> list[Any]:
    itens: list[Any] = []
    for cap in _CAPABILITIES.values():
        if cap.automations is None:
            continue
        itens.extend(cap.automations(cfg))
    return itens


def mixins() -> tuple[type, ...]:
    return tuple(m for cap in _CAPABILITIES.values() for m in cap.mixins)


def pending_label() -> str:
    """Como esta instalacao chama a colecao de pendencias/projetos.

    O nucleo nao tem colecao nenhuma: sem perfil isto e' vazio e a ferramenta
    ``anotar_pendencia`` nao entra no ToolSet. Quem publica o nome e' o perfil
    (``Capability.pending_label``), porque o vocabulario e' dele.
    """
    for cap in _CAPABILITIES.values():
        if cap.pending_label.strip():
            return cap.pending_label.strip()
    return ""


def views() -> dict[str, Any]:
    """Telas do web declaradas pelo perfil (vazio no repo publico)."""
    for cap in _CAPABILITIES.values():
        if cap.views:
            return dict(cap.views)
    return {}


def routes() -> tuple[Any, ...]:
    """Rotas HTTP declaradas pelo perfil, na ordem de registro."""
    return tuple(r for cap in _CAPABILITIES.values() for r in cap.routes)


def install_cli(parser: Any) -> None:
    """Deixa o perfil acrescentar subcomandos ao parser do `aya`."""
    for cap in _CAPABILITIES.values():
        if cap.cli_parser is None:
            continue
        try:
            cap.cli_parser(parser)
        except Exception:  # parser quebrado nao impede o resto do CLI
            import logging

            logging.getLogger("aya.capabilities").warning(
                "capacidade %s falhou ao registrar CLI", cap.id, exc_info=True
            )


def cli_command(name: str) -> Callable[..., Any] | None:
    """Handler do subcomando do perfil (``None`` quando o nucleo o conhece)."""
    for cap in _CAPABILITIES.values():
        handler = cap.cli_commands.get(name)
        if handler is not None:
            return handler
    return None


async def dashboard_payload(ctx: Any) -> dict[str, Any] | None:
    """Painel do primeiro perfil que declarar um (``None`` sem perfil)."""
    for cap in _CAPABILITIES.values():
        if cap.dashboard is None:
            continue
        try:
            dados = cap.dashboard(ctx)
            if inspect.isawaitable(dados):
                dados = await dados
        except Exception:  # painel quebrado nao derruba a abertura
            import logging

            logging.getLogger("aya.capabilities").warning(
                "capacidade %s falhou ao montar o painel", cap.id, exc_info=True
            )
            continue
        if isinstance(dados, dict) and dados:
            return dados
    return None


def briefing_spec(cfg: Any, spec_id: str) -> Callable[[Any], Any] | None:
    """Fabrica do ``BriefingSpec`` do perfil para ``spec_id`` (``None`` = sem)."""
    for cap in _CAPABILITIES.values():
        fabrica = cap.briefing_specs.get(spec_id)
        if fabrica is not None:
            return fabrica
    return None


def scoring_spec(cfg: Any, spec_id: str) -> Callable[[Any], Any] | None:
    """Fabrica da ``ScoringSpec`` do perfil para ``spec_id`` (``None`` = sem)."""
    for cap in _CAPABILITIES.values():
        fabrica = cap.scoring_specs.get(spec_id)
        if fabrica is not None:
            return fabrica
    return None


def config_models() -> dict[str, Any]:
    """Schema das secoes de config declaradas pelo perfil (vazio sem perfil)."""
    modelos: dict[str, Any] = {}
    for cap in _CAPABILITIES.values():
        modelos.update(cap.config_models)
    return modelos


def roles(cfg: Any = None) -> dict[str, str]:
    """Papeis declarados pelo perfil (secao/path do config -> frase)."""
    declarados: dict[str, str] = {}
    for cap in _CAPABILITIES.values():
        declarados.update(cap.roles)
    return declarados


def orchestrator_base(base: type) -> type:
    """Compõe o ``Orchestrator`` com os mixins que o perfil registrou.

    O nucleo define a classe com os seus mixins; quem chama
    (``cli_runtime``, ``serve``) passa por aqui para receber a composicao
    final. Sem perfil, devolve a propria base.
    """
    extras = mixins()
    if not extras:
        return base
    return type(base.__name__, (*extras, base), {"__module__": base.__module__})


__all__ = [
    "DEFAULT_PROFILE",
    "ENTRY_POINT_GROUP",
    "PROFILE_ENV",
    "Capability",
    "automations",
    "capabilities",
    "clear",
    "commands",
    "config_models",
    "configure",
    "ensure_loaded",
    "get",
    "mixins",
    "orchestrator_base",
    "pending_label",
    "persona_aliases",
    "personas",
    "register",
    "reset_loaded",
    "roles",
    "routes",
    "routines",
    "scoring_spec",
    "skills",
    "tools_for",
    "unregister",
    "views",
]
