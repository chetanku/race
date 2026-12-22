#!/bin/sh
# Starts Race and opens it in your browser. Options are passed on, for example: ./start.sh --demo
cd "$(dirname "$0")" || exit 1
if ! command -v uv >/dev/null 2>&1; then
  echo "Race needs uv, a small tool that runs Python programs."
  echo "See how to install it: https://docs.astral.sh/uv/getting-started/installation/"
  exit 1
fi
exec uv run --script race.py "$@"
