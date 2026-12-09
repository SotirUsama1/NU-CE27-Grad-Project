#!/usr/bin/env bash
# Rehearsal R2 only: a "fleet" container that starts (cidfile written, same name) but never opens port 9090.
exec docker run -i --rm ${FLEET_CIDFILE:+--cidfile "$FLEET_CIDFILE"} --name cyberscape-fleet redis:7-alpine sleep 600
