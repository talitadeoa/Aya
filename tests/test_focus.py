"""O estado do foco e' do motor; a astronomia e' vocabulario do perfil.

Cobre o ciclo de vida do ``FocusStore`` (definir, ler, limpar, vencer, o
ultimo aviso da lua) e o resolvedor ``focus_path``, que le so' o caminho da
secao do perfil. Nada aqui importa ``aya_personal``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from aya.focus import Focus, FocusStore, focus_path, period_label

# A fixture `orch` mora no teste do Orchestrator; importada aqui para o teste
# barato de que o motor sempre expoe `focus`.
from tests.test_orchestrator import orch  # noqa: F401


def test_set_current_clear(tmp_path):
    store = FocusStore(tmp_path / "focus.json")
    assert store.current is None

    focus = store.set("week", "  Foco da semana  ", ["estudar", "  ", "correr"])
    assert focus.period == "week"
    assert focus.label == "Foco da semana"
    assert focus.goals == ["estudar", "correr"]

    lido = store.current
    assert lido is not None
    assert lido.label == "Foco da semana"
    assert lido.start == focus.start
    assert lido.end == focus.end

    # Persistiu no disco: outro store ve o mesmo foco.
    assert FocusStore(tmp_path / "focus.json").current is not None

    store.clear()
    assert store.current is None
    assert FocusStore(tmp_path / "focus.json").current is None


def test_periodo_desconhecido_vira_week(tmp_path):
    store = FocusStore(tmp_path / "focus.json")
    focus = store.set("decada", "algo")
    assert focus.period == "week"
    # O fim e' 7 dias depois do inicio.
    inicio = datetime.fromisoformat(focus.start).date()
    fim = datetime.fromisoformat(focus.end).date()
    assert (fim - inicio) == timedelta(days=7)


def test_is_expired_antes_e_depois_do_fim(tmp_path):
    store = FocusStore(tmp_path / "focus.json")
    store.set("week", "semana")
    fim = datetime.fromisoformat(store.current.end).date()  # type: ignore[union-attr]

    assert store.is_expired(datetime.combine(fim, datetime.min.time())) is False
    depois = datetime.combine(fim + timedelta(days=1), datetime.min.time())
    assert store.is_expired(depois) is True

    # Sem foco definido, nunca vencido.
    store.clear()
    assert store.is_expired(depois) is False


def test_json_corrompido_devolve_none(tmp_path):
    path = tmp_path / "focus.json"
    path.write_text("{ isso nao e' json", encoding="utf-8")
    store = FocusStore(path)
    assert store.current is None
    # E ainda funciona: definir sobrescreve o lixo.
    assert store.set("week", "novo").label == "novo"
    assert store.current is not None


def test_json_que_nao_e_objeto(tmp_path):
    path = tmp_path / "focus.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    assert FocusStore(path).current is None


def test_last_moon_prompt(tmp_path):
    store = FocusStore(tmp_path / "focus.json")
    assert store.last_moon_prompt() == ""
    store.set_last_moon_prompt("2026-12-08")
    assert store.last_moon_prompt() == "2026-12-08"
    assert FocusStore(tmp_path / "focus.json").last_moon_prompt() == "2026-12-08"


def test_period_label():
    assert period_label("week") == "semanal"
    assert period_label("month") == "mensal"
    assert period_label("quarter") == "trimestral"
    # Desconhecido devolve o proprio valor (sem KeyError).
    assert period_label("decada") == "decada"


def test_focus_path_defaults():
    # Sem cfg, com extras vazio e sem `path`: default historico.
    default = Path.home() / ".config" / "aya" / "focus.json"
    assert focus_path(None) == default
    assert focus_path(SimpleNamespace(extras={})) == default
    assert focus_path(SimpleNamespace(extras={"focus": {}})) == default
    assert focus_path(SimpleNamespace(extras={"focus": {"path": "  "}})) == default


def test_focus_path_atributo_vence_extras(tmp_path):
    # O `secao()` do perfil le o atributo primeiro; o motor segue a mesma ordem.
    do_atributo = tmp_path / "atributo.json"
    do_extras = tmp_path / "extras.json"
    cfg = SimpleNamespace(
        focus=SimpleNamespace(path=str(do_atributo)),
        extras={"focus": {"path": str(do_extras)}},
    )
    assert focus_path(cfg) == do_atributo


def test_focus_path_extras_sem_atributo(tmp_path):
    alvo = tmp_path / "meu-focus.json"
    cfg = SimpleNamespace(extras={"focus": {"path": str(alvo)}})
    assert focus_path(cfg) == alvo

    # `~` e' expandido como no resto do repo.
    cfg = SimpleNamespace(extras={"focus": {"path": "~/focus.json"}})
    assert focus_path(cfg) == Path.home() / "focus.json"


def test_focus_path_atributo_vazio_usa_extras(tmp_path):
    do_extras = tmp_path / "extras.json"
    cfg = SimpleNamespace(
        focus=SimpleNamespace(path="  "),
        extras={"focus": {"path": str(do_extras)}},
    )
    assert focus_path(cfg) == do_extras


def test_focus_path_cai_no_default():
    default = Path.home() / ".config" / "aya" / "focus.json"
    # `cfg.focus` como dict e' o caminho do `extras` (nao um atributo valido).
    assert focus_path(SimpleNamespace(focus={"path": "/tmp/x.json"})) == default
    # `cfg.focus` sem `path`.
    assert focus_path(SimpleNamespace(focus=SimpleNamespace(status="x"))) == default
    # Nenhum dos dois.
    assert focus_path(SimpleNamespace()) == default


def test_focus_e_dataclass_default():
    focus = Focus()
    assert focus.period == "week"
    assert focus.goals == []


def test_orchestrator_expoe_focus(request):
    motor = request.getfixturevalue("orch")
    assert isinstance(motor.focus, FocusStore)
    # Sem `[focus] path` no config, cai no default historico (nao no data dir).
    assert motor.focus.path == Path.home() / ".config" / "aya" / "focus.json"
