#!/bin/bash
# Runs task_load_timing.py on Linux. Usage: task_load_timing.sh [artist email] [project]
# Key: SG_SCRIPT_KEY from the environment, or typed when asked.
if [ -z "$SG_SCRIPT_KEY" ]; then read -rsp "ShotGrid script key: " SG_SCRIPT_KEY; echo; export SG_SCRIPT_KEY; fi
exec "${PYTHON:-python3.11}" "$(dirname "$0")/task_load_timing.py" "$@"
