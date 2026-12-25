#!/bin/bash
# Start the SolarFleet edge app. Examples:
#   SOLARFLEET_URL=http://192.168.1.20:8000/api/edge/ingest ./run.sh
#   ./run.sh --sim                 (no hardware)
#   ./run.sh --port /dev/ttyUSB0
cd "$(dirname "$0")"
exec python3 edge.py "$@"
