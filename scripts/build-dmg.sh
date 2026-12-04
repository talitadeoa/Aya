#!/bin/bash
# Monta o Aya.app (casca nativa + web do `aya serve`) e embrulha num DMG.
#
# Dois modos:
#
#   scripts/build-dmg.sh                     # leve: usa o .venv do repo
#   scripts/build-dmg.sh --self-contained    # leva Python + deps no bundle
#
# No modo leve o app procura `.venv/bin/aya` subindo a partir do bundle,
# depois o PATH e ~/.local/bin: serve para rodar desta maquina, a partir do
# repo. No modo `--self-contained` o bundle carrega um CPython 3.12 completo
# (`python-build-standalone`, baixado pelo `uv`) com o pacote instalado em
# `Contents/Resources/runtime`: o app abre em qualquer Mac Intel sem repo, sem
# venv e sem instalar nada antes.
#
# Uso:
#   scripts/build-dmg.sh                 # monta build/Aya.app e build/Aya.dmg
#   scripts/build-dmg.sh --self-contained
#   scripts/build-dmg.sh --dry-run       # imprime os passos sem executar
#   scripts/build-dmg.sh --self-contained --dry-run
#
# Variaveis: AYA_PYTHON_VERSION (3.12), AYA_PYTHON_ARCH (vazio = arquitetura
# desta maquina; ex.: "x86_64" para gerar o bundle num Mac Apple Silicon),
# AYA_BUILD_DIR (padrao `<repo>/build`, usado pelos testes para nao apagar o
# build de quem esta trabalhando).
#
# Idempotente: apaga e recria `build/` a cada execucao. Assina ad-hoc
# (`codesign --sign -`): roda nesta maquina; para distribuir, troque o
# certificado e notarize (o `--self-contained` nao muda isso).

set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="${AYA_BUILD_DIR:-$RAIZ/build}"
APP="$BUILD/Aya.app"
CONTENTS="$APP/Contents"
MACOS="$CONTENTS/MacOS"
RESOURCES="$CONTENTS/Resources"
RUNTIME="$RESOURCES/runtime"
PACK="$RAIZ/packaging/mac"
ICONE="$RAIZ/aya/serve/static/icon.png"

PY_VERSION="${AYA_PYTHON_VERSION:-3.12}"
PY_ARCH="${AYA_PYTHON_ARCH:-}"

SELF=0
DRY=0
for arg in "$@"; do
    case "$arg" in
        --self-contained) SELF=1 ;;
        --dry-run) DRY=1 ;;
        -h|--help)
            sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            echo "opcao desconhecida: $arg" >&2
            exit 2
            ;;
    esac
done

exe() {
    if [[ $DRY -eq 1 ]]; then
        echo "[dry-run] $*"
    else
        echo "> $*"
        "$@"
    fi
}

passo() { echo "== $*"; }

command -v clang >/dev/null || { echo "erro: clang ausente (instale os Command Line Tools)"; exit 1; }
command -v sips >/dev/null || { echo "erro: sips ausente"; exit 1; }
command -v iconutil >/dev/null || { echo "erro: iconutil ausente"; exit 1; }
command -v hdiutil >/dev/null || { echo "erro: hdiutil ausente"; exit 1; }
if [[ $SELF -eq 1 ]]; then
    command -v uv >/dev/null || { echo "erro: uv ausente (https://docs.astral.sh/uv/)"; exit 1; }
fi

passo "limpando build/"
exe rm -rf "$BUILD"
exe mkdir -p "$MACOS" "$RESOURCES"

if [[ $SELF -eq 1 ]]; then
    passo "baixando CPython $PY_VERSION (python-build-standalone via uv)"
    # Instalacao isolada dentro do build: nao mexe no ~/.local/share/uv.
    exe uv python install "$PY_VERSION" --install-dir "$BUILD/py" --no-bin
    # O uv cria `<versao-exata>` e um symlink sem o patch. Resolver o link e
    # copiar o diretorio real (o symlink apontaria para fora do bundle).
    PY_SRC="$BUILD/py/cpython-${PY_VERSION}-macos-${PY_ARCH:-$(uname -m)}-none"
    if [[ $DRY -eq 1 ]]; then
        echo "[dry-run] ditto $PY_SRC/ $RUNTIME/python/"
    else
        [[ -d "$PY_SRC" ]] || { echo "erro: Python nao encontrado em $PY_SRC"; exit 1; }
        PY_REAL="$(cd "$PY_SRC" && pwd -P)"
        mkdir -p "$RUNTIME"
        ditto "$PY_REAL"/ "$RUNTIME/python/"
    fi
    exe rm -rf "$BUILD/py"

    passo "instalando a Aya no runtime embutido (sem tocar no repo)"
    # `--system` instala no site-packages do Python embutido; `--break-system-
    # packages` so existe para vencer a marca de "externally managed" do uv.
    # As dependencias sao as do pyproject: mesma versao da que roda na suite.
    exe uv pip install --system --break-system-packages \
        --python "$RUNTIME/python/bin/python3" -q "$RAIZ"
    PY_MINOR="$PY_VERSION"
    if [[ $DRY -eq 0 ]]; then
        PY_MINOR="$("$RUNTIME/python/bin/python3" -c \
            'import sys; print("%d.%d" % sys.version_info[:2])')"
    fi
    SITE="$RUNTIME/python/lib/python${PY_MINOR}/site-packages"
    # So o que nao e codigo util: bytecode gerado aqui (o bundle recria se
    # precisar). Nada de apagar pacote: faster-whisper importa `av` e o VAD usa
    # `onnxruntime` -- o modo voz do web roda a transcricao no motor.
    exe find "$SITE" -name "__pycache__" -type d -prune -exec rm -rf {} +
    exe find "$SITE" -name "*.pyc" -type f -delete

    # Recompilar o bytecode AGORA e o que separa 11s de 8s no primeiro boot
    # (o app tem 15s de janela para o /health responder). Custa ~1s no build e
    # evita que a primeira abertura numa maquina limpa caia no alerta de
    # timeout so porque o Python compilava o aya inteiro na hora.
    exe "$RUNTIME/python/bin/python3" -m compileall -q "$SITE"

    passo "montando o lancador (python -m aya) e o config de estreia"
    exe cp "$PACK/aya-launcher.sh" "$RUNTIME/aya"
    exe chmod 755 "$RUNTIME/aya"
fi

passo "compilando a casca (Objective-C, sem Xcode)"
exe clang -framework Cocoa -framework WebKit -fobjc-arc \
    -o "$MACOS/Aya" "$PACK/AyaApp.m"

passo "gerando o icone .icns a partir de $ICONE"
exe mkdir -p "$BUILD/AppIcon.iconset"
# O `icon.png` e 240x240: ampliar isso para 1024 dava icone serrilhado no Dock.
# O `icon.svg` e a MESMA arte em vetor, entao 512/1024 saem do SVG (sips
# rasteriza) e os tamanhos pequenos usam a arte nitida que veio do PNG. Sem
# SVG (ou sem rasterizador) cai de volta no PNG ampliado: o build nao para.
VETOR="$RAIZ/aya/serve/static/icon.svg"
fonte_icone() {
    local tam="$1"
    if [[ $tam -ge 512 && -f "$VETOR" ]] && [[ $DRY -eq 0 ]]; then
        if sips -s format png -Z "$tam" "$VETOR" --out "$2" >/dev/null 2>&1; then
            return 0
        fi
    fi
    exe sips -z "$tam" "$tam" "$ICONE" --out "$2" >/dev/null
}
# Conjunto completo exigido pelo iconutil: base + @2x para cada tamanho.
for tam in 16 32 128 256 512; do
    fonte_icone "$tam" "$BUILD/AppIcon.iconset/icon_${tam}x${tam}.png"
    fonte_icone "$((tam * 2))" "$BUILD/AppIcon.iconset/icon_${tam}x${tam}@2x.png"
done
exe iconutil -c icns "$BUILD/AppIcon.iconset" -o "$RESOURCES/AppIcon.icns"
exe rm -rf "$BUILD/AppIcon.iconset"

passo "montando o bundle"
exe cp "$PACK/Info.plist" "$CONTENTS/Info.plist"
exe bash -c 'printf "APPL????" > "$1/Contents/PkgInfo"' _ "$APP"

passo "assinando ad-hoc (runtime primeiro: o .app sela os bytes dos filhos)"
if [[ $SELF -eq 1 ]]; then
    exe codesign --force --sign - "$RUNTIME/python/bin/python3"
    exe codesign --force --sign - "$RUNTIME/aya"
fi
exe codesign --force --deep --sign - "$APP"

passo "embrulhando o DMG"
NOME="Aya"
if [[ $SELF -eq 1 ]]; then
    NOME="Aya-self-contained"
fi
exe hdiutil create -volname "Aya" -srcfolder "$APP" -ov -format UDZO "$BUILD/$NOME.dmg"

passo "pronto"
echo "app:  $APP"
echo "dmg:  $BUILD/$NOME.dmg"
if [[ $SELF -eq 1 ]]; then
    echo "runtime: $RUNTIME (Python $PY_VERSION ${PY_ARCH:-$(uname -m)})"
fi
