#!/usr/bin/env bash

# NHS Desktop Launcher
# Default: use project virtual environment

set -Eeuo pipefail

# Always resolve the project directory relative to this script
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

USE_VENV=true
TESTING=false

# Process launcher arguments
for arg in "$@"; do
    case "$arg" in
        --no_venv)
            USE_VENV=false
            ;;
        --testing)
            TESTING=true
            ;;
        *)
            echo "[NHSD] Unknown option: $arg"
            echo "Usage: ./start_nhsd.sh [--no_venv] [--testing]"
            exit 1
            ;;
    esac
done

# Select Python interpreter
if [[ "$USE_VENV" == true ]]; then
    PYTHON="$PROJECT_DIR/.venv/bin/python"

    if [[ ! -x "$PYTHON" ]]; then
        echo "[NHSD] ERROR: Virtual environment not found!"
        echo "[NHSD] Expected: $PYTHON"
        echo "[NHSD] Run: make venv-ide"
        exit 1
    fi
else
    PYTHON="$(command -v python || true)"

    if [[ -z "$PYTHON" ]]; then
        echo "[NHSD] ERROR: System Python not found!"
        exit 1
    fi
fi

# Testing environment flag (requires application support)
if [[ "$TESTING" == true ]]; then
    export NHSD_TESTING=1
    echo "[NHSD] TESTING MODE"
fi

echo "[NHSD] Project: $PROJECT_DIR"
echo "[NHSD] Python:  $PYTHON"

if [[ "$USE_VENV" == true ]]; then
    echo "[NHSD] Environment: virtual environment"
else
    echo "[NHSD] Environment: system Python"
fi

echo "[NHSD] Starting NHS Desktop..."

exec "$PYTHON" -m nhsd "$@"
