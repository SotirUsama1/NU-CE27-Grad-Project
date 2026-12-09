# Sourced first by every step script. Finds the session even in a fresh shell (the agent shell keeps no exports).
export ROOT=/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project
export FEAT="$ROOT/docs/plans/C1b-live-navigation"
export SESSION="${SESSION:-$(cat "$FEAT/sessions/CURRENT" 2>/dev/null)}"
if [ -z "$SESSION" ] || [ ! -f "$SESSION/lib.sh" ]; then
  echo "STOP: no session (run qs/step0.sh first)" >&2
  exit 1
fi
. "$SESSION/lib.sh"
