#!/usr/bin/env bash
# Step 4: start the fleet in the background. docker writes the container ID to fleet.cid at creation
# (runFleetBridge FLEET_CIDFILE), and it is copied to fleet.id at once, so teardown owns the container even if
# the bridge never comes up. Run with the Bash tool's run_in_background (it can take more than 10 minutes).
# Rehearsal only: FLEET_LAUNCHER=<script> FLEET_WAIT_S=<seconds>.
. /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation/qs/prelude.sh || exit 1
name_free cyberscape-fleet; port_free 9090
launcher="${FLEET_LAUNCHER:-$ROOT/Sim/gzScripts/runFleetBridge}"; wait_s="${FLEET_WAIT_S:-900}"
rm -f "$SESSION/fleet.cid"
# Own DDS domain for the session (added after trials 2-3: a second /husky1/controller_manager answered on the
# shared default domain). Recorded in the session folder; 0 or unset would mean the shared default.
domain="${FLEET_ROS_DOMAIN_ID:-42}"; echo "$domain" > "$SESSION/ros_domain_id"; echo "ROS_DOMAIN_ID=$domain"
( cd "$ROOT" && export FLEET_CIDFILE="$SESSION/fleet.cid" ROS_DOMAIN_ID="$domain" && exec nohup "$launcher" ) \
  > "$SESSION/fleet.log" 2>&1 < /dev/null &
echo $! > "$SESSION/fleet.pid"
save_id() { [ -s "$SESSION/fleet.cid" ] && [ ! -s "$SESSION/fleet.id" ] && cp "$SESSION/fleet.cid" "$SESSION/fleet.id"; return 0; }
up=0
for i in $(seq 1 "$wait_s"); do
  save_id
  kill -0 "$(cat "$SESSION/fleet.pid")" 2>/dev/null || { save_id; blocked "fleet launcher exited: read fleet.log"; }
  port_open 9090 && { up=1; break; }
  sleep 1
done
save_id
[ "$up" = 1 ] || blocked "rosbridge port 9090 not open after $wait_s s (fleet.id: $(cat "$SESSION/fleet.id" 2>/dev/null || echo none))"
[ -s "$SESSION/fleet.id" ] || die "port 9090 is open but this session has no fleet.id (foreign bridge?)"
grep -q "colcon build failed" "$SESSION/fleet.log" && die "colcon build failed"
grep -E "Summary: [0-9]+ packages finished" "$SESSION/fleet.log" || die "no colcon summary in fleet.log"
# Health gate (added after trial 2, whose launch lost husky1's controllers and then exited): an open 9090 is
# not a ready fleet. Wait until every robot's Nav2 navigation lifecycle manager reports "Managed nodes are
# active"; a dead process, a failed bring-up or an exited launcher is BLOCKED before any runner command.
health_s="${FLEET_HEALTH_S:-600}"; ready=0
for i in $(seq 1 "$health_s"); do
  kill -0 "$(cat "$SESSION/fleet.pid")" 2>/dev/null || blocked "fleet launcher exited during bring-up: read fleet.log"
  bad=$(grep -m1 -E "process has died|Failed to bring up all requested nodes|Failed to configure controller" "$SESSION/fleet.log")
  [ -n "$bad" ] && blocked "fleet bring-up failed: $(echo "$bad" | cut -c1-200)"
  n=0
  for r in husky1 husky2 jackal1; do
    grep -qE "\[$r\.lifecycle_manager_navigation\]: .*Managed nodes are active" "$SESSION/fleet.log" && n=$((n+1))
  done
  [ "$n" = 3 ] && { ready=1; break; }
  sleep 1
done
[ "$ready" = 1 ] || blocked "Nav2 not active on all three robots after $health_s s"
echo "fleet up: container $(cut -c1-12 "$SESSION/fleet.id"); Nav2 active on husky1, husky2, jackal1"
