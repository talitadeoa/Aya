"""O diretorio `tests/com_perfil/` roda COM perfil; o resto, sem.

A fixture autouse `sem_perfil_instalado` de `tests/conftest.py` vale para a
suite inteira e aqui e neutralizada: estes testes existem exatamente para
provar o caminho contrario (o nucleo com uma capacidade instalada).
"""

from __future__ import annotations

import pytest

from aya import capabilities


@pytest.fixture(autouse=True)
def perfil_ligado(monkeypatch):
    """Desliga a fixture do nucleo e nao registra nada por conta propria."""
    monkeypatch.setenv(capabilities.PROFILE_ENV, "tests.perfil_de_teste")
    capabilities.clear()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    capabilities.reset_loaded()
