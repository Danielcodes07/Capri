#!/usr/bin/env bash
# Capri launcher for Linux: double-click (run in terminal) or ./start.sh
cd "$(dirname "$(readlink -f "$0")")" || exit 1
if [ ! -x ".venv/bin/python" ]; then
  echo "Capri is not set up yet. Run this first:"
  echo "  python3 scripts/setup.py"
  read -r -p "Press Enter to close..." _
  exit 1
fi
".venv/bin/python" -m assistant.app "$@"
status=$?
if [ $status -ne 0 ]; then
  echo
  echo "Capri stopped with an error (code $status). See logs/app.log, or run:"
  echo "  .venv/bin/python scripts/doctor.py"
  read -r -p "Press Enter to close..." _
fi
exit $status
