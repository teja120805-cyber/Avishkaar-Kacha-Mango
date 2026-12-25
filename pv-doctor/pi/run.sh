#!/bin/bash
# Start PV Doctor. Usage: ./run.sh          (simulator only)
#                         ./run.sh esp      (also connect to the ESP over USB)
cd "$(dirname "$0")"
if [ "$1" = "esp" ]; then
  exec python3 server.py --serial auto --port 8000
else
  exec python3 server.py --port 8000
fi
