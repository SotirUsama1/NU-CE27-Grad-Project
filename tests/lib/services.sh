# Throwaway Postgres (with backend/sql/schema.sql) and Redis on dynamic ports, stopped when the caller exits.
# Source it, then call start_services; it exports DATABASE_URL and REDIS_URL. Needs ROOT set to the repo root.

_svc_pg="" _svc_rd=""
stop_services() { [ -n "$_svc_pg$_svc_rd" ] && docker stop $_svc_pg $_svc_rd >/dev/null 2>&1 || true; }

start_services() {
    trap stop_services EXIT
    _svc_pg=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_USER=ops -e POSTGRES_PASSWORD=ops \
        -e POSTGRES_DB=ops -v "$ROOT/backend/sql/schema.sql:/docker-entrypoint-initdb.d/01-schema.sql:ro" \
        postgres:16-alpine)
    _svc_rd=$(docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine)
    export DATABASE_URL="postgresql://ops:ops@$(docker port "$_svc_pg" 5432/tcp | head -1)/ops"
    export REDIS_URL="redis://$(docker port "$_svc_rd" 6379/tcp | head -1)/0"
    for _ in $(seq 90); do
        docker exec -e PGPASSWORD=ops "$_svc_pg" psql -h 127.0.0.1 -U ops -d ops -Atqc \
            "select to_regclass('public.robots') is not null" 2>/dev/null | grep -qx t &&
            docker exec "$_svc_rd" redis-cli ping 2>/dev/null | grep -qx PONG && return 0
        sleep 1
    done
    echo "services did not start" >&2
    return 1
}

# Run a command in the backend test image as the calling user, with the repo and git mounted.
in_backend() {
    local gc
    gc="$(cd "$ROOT" && cd "$(git rev-parse --git-common-dir)" && pwd)"
    docker run --rm --network host -u "$(id -u):$(id -g)" -e HOME=/tmp \
        -v "$ROOT:$ROOT" -v "$gc:$gc:ro" -w "$ROOT/backend" \
        -e DATABASE_URL="$DATABASE_URL" -e REDIS_URL="$REDIS_URL" -e OPENAI_API_KEY= -e LLM_PROVIDER= -e PYTHONPATH=src \
        cyberscape/backend-tests "$@"
}
