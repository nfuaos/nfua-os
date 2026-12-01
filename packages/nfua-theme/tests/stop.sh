#!/bin/bash
# tests/stop.sh <workdir>: stop everything env.sh started
for p in $(tac "$1/pids"); do kill $p 2>/dev/null; done
