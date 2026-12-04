#!/bin/zsh
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
export AYA_CONFIG="$REPO_DIR/config/config.toml"
export AYA_DOTENV="$REPO_DIR/config/.env"
export AYA_DATA_DIR="$REPO_DIR/data"
cd "$REPO_DIR" || exit 1
exec "$REPO_DIR/.venv/bin/aya" "$@"
