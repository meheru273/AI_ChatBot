#!/bin/sh
# Registers (or updates) the Debezium connector. PUT is idempotent: running it
# again with the same config changes nothing.
set -eu
CONNECT=http://connect:8083

until curl -fs "$CONNECT/connectors" > /dev/null; do sleep 2; done

curl -fs -X PUT -H "Content-Type: application/json" \
  --data @/platform/menu-cdc.json "$CONNECT/connectors/menu-cdc/config" > /dev/null

sleep 3
curl -fs "$CONNECT/connectors/menu-cdc/status"
echo
