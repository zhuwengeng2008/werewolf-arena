#!/bin/bash
set -e
cd "$1"; export PYTHONPATH="$1" PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1
p=/tmp/review31/Python-3.9.25/python
name="$5"
"$p" /tmp/v311/dev_eval.py "$2" "$3" "$4" "$name" > /tmp/v311/logs/$name.log 2>&1
