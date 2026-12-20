#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
source .venv/bin/activate
if [[ requirements.txt -nt .venv/.installed || ${1:-} == --update ]]; then
    python -m pip install -U -r requirements.txt
    touch .venv/.installed
fi
if [[ ! -f .env ]]; then
    install -m 600 .env.example .env
fi
exec python main.py
