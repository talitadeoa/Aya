#!/bin/sh
# aya-launcher.sh — entrada do motor self-contained dentro do Aya.app.
#
# Vai para `Aya.app/Contents/Resources/runtime/aya` no bundle
# (`scripts/build-dmg.sh --self-contained`). O Python e o site-packages ficam
# ao lado (`runtime/python`), entao nada aqui aponta para o repo nem para o
# `.venv` de quem construiu: o bundle roda movido, sem instalacao previa.
#
# O `aya` do PATH continua funcionando para quem tem o repo (`Abrir
# Aya.command`); este script so existe para o app.

set -eu

AQUI=$(cd "$(dirname "$0")" && pwd)
PY="$AQUI/python/bin/python3"

if [ ! -x "$PY" ]; then
    echo "runtime ausente: $PY" >&2
    echo "o bundle foi montado sem --self-contained? rode scripts/build-dmg.sh" >&2
    exit 1
fi

# Primeira execucao numa maquina limpa: sem config o motor sobe com defaults e
# a pessoa nao tem onde por a chave do provedor. Criar o template e idempotente
# (nunca sobrescreve) e e o mesmo que `aya config --init`.
CONFIG=${AYA_CONFIG:-${HOME:-/tmp}/.config/aya/config.toml}
if [ ! -f "$CONFIG" ]; then
    "$PY" -m aya config --init >/dev/null 2>&1 || true
fi

exec "$PY" -m aya "$@"
