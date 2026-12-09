#!/usr/bin/env bash
# Step 0: create a new session folder, its env.sh (scratch settings, no real secret) and lib.sh; make it CURRENT.
# Optional: SESSION_NAME=<name> (rehearsals use rehearsal-r1-..., rehearsal-r2-...).
ROOT=/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project
FEAT="$ROOT/docs/plans/C1b-live-navigation"
SESSION="$FEAT/sessions/${SESSION_NAME:-$(date -u +%Y%m%dT%H%M%SZ)}"
[ -e "$SESSION" ] && { echo "STOP: $SESSION already exists; sessions are never reused" >&2; exit 1; }
mkdir -p "$SESSION" || exit 1
cat > "$SESSION/env.sh" <<'ENV'
export DATABASE_URL=postgresql://c1b:c1b@127.0.0.1:55433/c1b
export REDIS_URL=redis://127.0.0.1:56380/0
export ROSBRIDGE_WS_URL=ws://127.0.0.1:9090
export AUTH_API_KEY=c1b-local-key
export OPENAI_API_KEY=
export DISPATCH_RETRY_COOLDOWN_S=1.0
ENV
cat > "$SESSION/lib.sh" <<'LIB'
die() { echo "STOP: $*" >&2; exit 1; }
blocked() { echo "STOP: BLOCKED: $*" >&2; exit 2; }
# name_free NAME: blocked if any container (running or stopped) already has this exact name
name_free() { [ -z "$(docker ps -aq --filter "name=^/$1\$")" ] || blocked "container name $1 already in use (not this session's); resolve by hand"; }
# port_free PORT: blocked if anything listens on 127.0.0.1:PORT
port_free() { if (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; then blocked "port $1 already in use: $(ss -ltnpH "sport = :$1" 2>/dev/null | head -1)"; fi; }
port_open() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
# listener_pid PORT: pid of the process listening on PORT (same user only)
listener_pid() { ss -ltnpH "sport = :$1" 2>/dev/null | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2; }
# expect_exit GOT WANT LABEL
expect_exit() { [ "$1" = "$2" ] || die "$3 exited $1, expected $2"; }
LIB
echo "$SESSION" > "$FEAT/sessions/CURRENT"
echo "SESSION=$SESSION"
