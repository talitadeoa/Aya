"""Como o perfil e' descoberto: entry point instalado, nome, ou nada.

Tres portas e uma regra: o motor carrega **um** perfil. A ordem e'

1. ``AYA_PROFILE`` com nome (override explicito de teste/desenvolvimento);
2. ``AYA_PROFILE=""`` -> nenhum perfil (e' o que a suite do publico usa);
3. variavel ausente -> entry point ``aya.profiles``; sem entry point, o nome
   legado ``aya_personal`` (compatibilidade ate' a E8).

O que estes testes protegem: a instalacao normal ser `uv pip install` do perfil,
sem `sys.path` na mao, sem shim por symlink e sem `AYA_PROFILE` apontando para
nome de modulo.

Cada teste **esconde** o que estiver instalado no venv (`metadata.entry_points`
e o pacote legado): a maquina de quem roda a suite nao pode mudar o resultado.
"""

from __future__ import annotations

import importlib
import sys
from importlib import metadata

import pytest

from aya import capabilities


@pytest.fixture(autouse=True)
def sem_perfil(monkeypatch):
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    capabilities.reset_loaded()


@pytest.fixture
def ambiente_limpo(monkeypatch, tmp_path):
    """Isola o teste do venv: sem entry points reais e sem perfil instalado.

    `sys.path` zerado de `site-packages` e' agressivo demais (o motor precisa
    dele); em vez disso o teste injeta a propria fonte de entry points e forca
    o caminho legado a falhar, que e' o que aconteceria numa maquina sem perfil.
    """
    pontos: list[metadata.EntryPoint] = []

    def falsos(*, group: str, **_: object):
        return tuple(p for p in pontos if p.group == group)

    monkeypatch.setattr(metadata, "entry_points", falsos)
    monkeypatch.setattr(capabilities, "_importar_por_nome", lambda nome: None)
    return pontos


def _instalar_perfil(tmp_path, monkeypatch, *, nome: str = "perfil_de_prova", corpo: str = ""):
    """Um perfil de verdade: pacote no `sys.path` + o entry point dele.

    Reproduz o que `uv pip install` faz — o pacote importavel **e** a metadata
    que o motor le. Sem a segunda, o caminho de producao nao estaria testado.
    """
    pacote = tmp_path / nome
    pacote.mkdir()
    (pacote / "__init__.py").write_text(
        corpo
        or (
            "from aya.capabilities import Capability\n"
            "from aya.capabilities import register as registrar\n"
            "\n"
            "def register():\n"
            f"    registrar(Capability(id='{nome}'))\n"
        ),
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    # O mesmo nome de pacote entre testes (`sys.modules` e' global): sem isto o
    # segundo teste recebe o modulo do primeiro e "perfil quebrado" passa.
    monkeypatch.delitem(sys.modules, nome, raising=False)
    return metadata.EntryPoint(
        name=nome, value=nome, group=capabilities.ENTRY_POINT_GROUP
    )


def test_entry_point_instalado_carrega_sozinho(tmp_path, monkeypatch, ambiente_limpo):
    """Sem `AYA_PROFILE`: o perfil instalado com entry point e' descoberto."""
    ambiente_limpo.append(_instalar_perfil(tmp_path, monkeypatch))
    monkeypatch.delenv(capabilities.PROFILE_ENV)
    capabilities.reset_loaded()
    capabilities.ensure_loaded()
    assert [c.id for c in capabilities.capabilities()] == ["perfil_de_prova"]


def test_dois_perfis_instalados_e_erro_com_acao(tmp_path, monkeypatch, ambiente_limpo):
    """O motor carrega um perfil. Dois instalados = falha, nao adivinhacao."""
    ambiente_limpo.append(_instalar_perfil(tmp_path, monkeypatch, nome="perfil_um"))
    ambiente_limpo.append(_instalar_perfil(tmp_path, monkeypatch, nome="perfil_dois"))
    monkeypatch.delenv(capabilities.PROFILE_ENV)
    capabilities.reset_loaded()
    with pytest.raises(RuntimeError) as exc:
        capabilities.ensure_loaded()
    mensagem = str(exc.value)
    assert capabilities.ENTRY_POINT_GROUP in mensagem
    assert "AYA_PROFILE" in mensagem


def test_entry_point_quebrado_sobe_em_vez_de_rodar_pela_metade(
    tmp_path, monkeypatch, ambiente_limpo
):
    """Bug no perfil instalado nao pode virar 'app generico' silencioso."""
    ambiente_limpo.append(
        _instalar_perfil(tmp_path, monkeypatch, corpo="import modulo_que_nao_existe\n")
    )
    monkeypatch.delenv(capabilities.PROFILE_ENV)
    capabilities.reset_loaded()
    with pytest.raises(ModuleNotFoundError):
        capabilities.ensure_loaded()


def test_env_vazia_ignora_ate_o_perfil_instalado(tmp_path, monkeypatch, ambiente_limpo):
    """`AYA_PROFILE=""` desliga mesmo com entry point no ambiente."""
    ambiente_limpo.append(_instalar_perfil(tmp_path, monkeypatch))
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.reset_loaded()
    capabilities.ensure_loaded()
    assert capabilities.capabilities() == ()


def test_perfil_por_nome_ganha_do_entry_point(tmp_path, monkeypatch, ambiente_limpo):
    """O override por nome e' de teste/desenvolvimento e tem precedencia."""
    ambiente_limpo.append(_instalar_perfil(tmp_path, monkeypatch, nome="perfil_instalado"))
    (tmp_path / "perfil_local").mkdir()
    (tmp_path / "perfil_local" / "__init__.py").write_text(
        "from aya.capabilities import Capability\n"
        "from aya.capabilities import register as registrar\n"
        "\n"
        "def register():\n"
        "    registrar(Capability(id='perfil_local'))\n",
        encoding="utf-8",
    )
    # O override por nome usa o importlib real, nao o `ambiente_limpo`.
    monkeypatch.undo()
    monkeypatch.setenv(capabilities.PROFILE_ENV, "perfil_local")
    monkeypatch.syspath_prepend(str(tmp_path))
    capabilities.reset_loaded()
    capabilities.ensure_loaded()
    assert [c.id for c in capabilities.capabilities()] == ["perfil_local"]


def test_sem_entry_point_e_sem_aya_personal_o_boot_e_generico(
    monkeypatch, ambiente_limpo
):
    """O caso do repo publico: grupo vazio, pacote legado ausente, nada quebra."""
    monkeypatch.delenv(capabilities.PROFILE_ENV)
    capabilities.reset_loaded()
    capabilities.ensure_loaded()
    assert capabilities.capabilities() == ()


def test_pacote_legado_ainda_carrega_sem_entry_point(tmp_path, monkeypatch):
    """Compatibilidade ate' a E8: `aya_personal` instalado sem entry point.

    E' o estado da instalacao antiga (shim por symlink). Some quando a E8
    remover o caminho por nome.
    """
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    (tmp_path / "aya_personal").mkdir()
    (tmp_path / "aya_personal" / "__init__.py").write_text(
        "from aya.capabilities import Capability\n"
        "from aya.capabilities import register as registrar\n"
        "\n"
        "def register():\n"
        "    registrar(Capability(id='legado'))\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    # `sys.modules` pode ja' ter o `aya_personal` do venv: tira para o teste
    # medir o pacote dele, nao o do desenvolvedor.
    monkeypatch.delitem(sys.modules, "aya_personal", raising=False)
    monkeypatch.delenv(capabilities.PROFILE_ENV)
    capabilities.reset_loaded()
    capabilities.ensure_loaded()
    assert [c.id for c in capabilities.capabilities()] == ["legado"]
