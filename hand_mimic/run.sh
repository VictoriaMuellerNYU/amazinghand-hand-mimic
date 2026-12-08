#!/bin/sh
# Run a script with the "amazinghand" conda env's python, with NO conda process in between.
#   hand_mimic/run.sh hand_mimic/tools/test_driver.py --ctrlc
# Why not "conda run": it does not pass the keyboard to Python unless --no-capture-output,
# and on Ctrl+C conda itself exits ("CondaError: KeyboardInterrupt") while our safe stop is
# still running, so the shell prompt comes back before the hand is open.
PY="$(conda info --base)/envs/amazinghand/bin/python"
if [ ! -x "$PY" ]; then
  echo "run.sh: cannot find $PY (is the conda env 'amazinghand' installed?)" >&2
  exit 1
fi
exec "$PY" "$@"
