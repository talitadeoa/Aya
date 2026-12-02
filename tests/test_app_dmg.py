"""Testes do empacotamento do app macOS (casca nativa + web do `gaia serve`).

A suite inteira roda em Linux no CI e nao toca rede/hardware; estes testes sao
marcados para rodar so no macOS, onde existem `clang` (com Cocoa/WebKit), `sips`,
`iconutil` e `hdiutil`. Validam contrato estatico e o modo `--dry-run` do script
(sem abrir janela, sem compilar e sem montar DMG de verdade).

O que importa para o repo nao quebrar em silencio:

* o ``Info.plist`` do bundle tem os campos que o LaunchServices exige
  (CFBundleExecutable, CFBundleIdentifier, CFBundlePackageType=APPL);
* o ``GaiaApp.m`` compila limpo com o toolchain do macOS (o Swift destes
  CommandLineTools esta com ``module.modulemap`` duplicado, por isso ObjC);
* o script de build existe, e executavel e tem o caminho do fonte e do icone
  corretos (o ``icon.png`` do web vira o ``AppIcon.icns`` do bundle).
"""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin", reason="empacotamento macOS so roda no macOS"
)

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "build-dmg.sh"
PLIST = RAIZ / "packaging" / "mac" / "Info.plist"
FONTE = RAIZ / "packaging" / "mac" / "GaiaApp.m"
ICONE = RAIZ / "gaia" / "serve" / "static" / "icon.png"

_REQUER = (
    ("clang", "clang ausente"),
    ("sips", "sips ausente"),
    ("iconutil", "iconutil ausente"),
    ("hdiutil", "hdiutil ausente"),
)


def _ferramentas() -> list[str]:
    return [nome for nome, _ in _REQUER if shutil.which(nome) is None]


def test_info_plist_do_bundle_e_valido():
    """O LaunchServices precisa destes campos; sem eles o app nao abre."""
    dados = plistlib.loads(PLIST.read_bytes())
    assert dados["CFBundleExecutable"] == "Gaia"
    assert dados["CFBundleIdentifier"] == "dev.gaia.app"
    assert dados["CFBundlePackageType"] == "APPL"
    assert dados["CFBundleIconFile"] == "AppIcon"


def test_fonte_objetivec_compila(tmp_path: Path):
    """Objetivo-C de proposito (o Swift do CLT esta quebrado aqui): compila limpo."""
    if _ferramentas():
        pytest.skip("faltam ferramentas: " + ", ".join(_ferramentas()))
    saida = tmp_path / "Gaia"
    proc = subprocess.run(
        [
            "clang",
            "-framework",
            "Cocoa",
            "-framework",
            "WebKit",
            "-fobjc-arc",
            "-o",
            str(saida),
            str(FONTE),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert saida.exists()


def test_icone_da_casca_vem_do_web():
    """A casca nao inventa icone: reaproveita o `icon.png` que o web ja usa."""
    assert ICONE.is_file()
    # O script referencia o caminho literal (nao um copy & paste de outro icone).
    texto = SCRIPT.read_text(encoding="utf-8")
    assert 'gaia/serve/static/icon.png' in texto


def test_build_dry_run_nao_toca_no_disco(tmp_path: Path):
    """`--dry-run` imprime os passos sem compilar nem criar build/.

    Usa `GAIA_BUILD_DIR` no ``tmp_path``: o teste nao pode apagar o
    ``build/`` de quem esta trabalhando (foi assim que um bundle de 5 min de
    build sumiu no meio do desenvolvimento).
    """
    if _ferramentas():
        pytest.skip("faltam ferramentas: " + ", ".join(_ferramentas()))
    alvo = tmp_path / "build"
    proc = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run"],
        capture_output=True,
        text=True,
        cwd=RAIZ,
        env={**os.environ, "GAIA_BUILD_DIR": str(alvo)},
    )
    assert proc.returncode == 0, proc.stderr
    saida = proc.stdout + proc.stderr
    assert "[dry-run]" in saida
    assert "clang" in saida
    assert "iconutil" in saida
    assert "hdiutil" in saida
    assert not alvo.exists()


def test_self_contained_dry_run_embute_o_runtime(tmp_path: Path):
    """`--self-contained` baixa o Python e instala a Gaia no bundle.

    O contrato que importa: o runtime fica DENTRO do `Contents/Resources`
    (nada de symlink apontando para o `~/.local/share/uv` de quem construiu),
    o lancador que a casca chama e o `runtime/gaia`, e o Python embutido recebe
    a instancia do pacote. Tudo isso so aparece no `--dry-run`.
    """
    if shutil.which("uv") is None:
        pytest.skip("uv ausente")
    proc = subprocess.run(
        ["bash", str(SCRIPT), "--self-contained", "--dry-run"],
        capture_output=True,
        text=True,
        cwd=RAIZ,
        env={**os.environ, "GAIA_BUILD_DIR": str(tmp_path / "build")},
    )
    assert proc.returncode == 0, proc.stderr
    saida = proc.stdout + proc.stderr
    # Python embutido, baixado para dentro do build (nao para o home).
    assert "uv python install" in saida
    assert "--install-dir" in saida
    # A Gaia instalada no site-packages do Python embutido.
    assert "Resources/runtime/python/bin/python3" in saida
    assert "--break-system-packages" in saida
    # Lancador que a casca executa (resolverGaia -> runtime/gaia).
    assert "runtime/gaia" in saida
    assert "gaia-launcher.sh" in saida
    # Assinatura do runtime antes do .app (o selo cobre os bytes dos filhos).
    assert "runtime/python/bin/python3" in saida
    assert "-format UDZO" in saida


def test_casca_prefere_o_runtime_embutido():
    """Self-contained so funciona se o runtime vier ANTES do `.venv` do repo.

    A ordem de `resolverGaia` e o contrato: `GAIA_BINARY`, runtime embutido,
    `.venv/bin/gaia` subindo a arvore, PATH, `~/.local/bin`. Se alguem mover o
    runtime para depois do `.venv`, o app aberto do `/Applications` volta a
    falhar com "nao encontrei o binario" -- e o teste pega isso sem abrir app.
    """
    fonte = FONTE.read_text(encoding="utf-8")
    i_embutido = fonte.index("runtime/gaia")
    i_venv = fonte.index(".venv/bin/gaia")
    assert i_embutido < i_venv, "runtime embutido vem antes do .venv do repo"
    # Era aqui que o `while` subindo a arvore girava para sempre: na raiz,
    # `URLByDeletingLastPathComponent` devolve `/..` e `.path` nunca igualava
    # `/`. A comparacao agora e normalizada (e/ou termina em nil).
    assert "isEqualToString:atual.path" not in fonte
    assert "stringByStandardizingPath" in fonte


def test_lancador_usa_o_python_ao_lado():
    """O lancador nao pode depender do repo, do PATH nem do `.venv`."""
    lancador = RAIZ / "packaging" / "mac" / "gaia-launcher.sh"
    texto = lancador.read_text(encoding="utf-8")
    assert '"$AQUI/python/bin/python3"' in texto
    assert "-m gaia" in texto
    # A estreia cria o config (mesmo efeito do `gaia config --init`).
    assert "config --init" in texto
    # Nada apontando para o repo de quem construiu.
    assert str(RAIZ) not in texto
