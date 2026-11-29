#!/bin/sh
# Both containers have only loopback. PostgreSQL 16 shares a Unix socket with pytest.
set -eu
cd "$(dirname "$0")/.."
image=$(docker build --quiet ./backend)
socket_volume=$(docker volume create)
database=
cleanup() {
    if [ -n "$database" ]; then docker rm -f "$database" >/dev/null; fi
    docker volume rm "$socket_volume" >/dev/null
}
trap cleanup EXIT
database=$(docker run --detach --network none --tmpfs /var/lib/postgresql/data \
    --volume "$socket_volume:/var/run/postgresql" --env POSTGRES_PASSWORD=synthetic-offline-test postgres:16)
tries=0
until docker exec "$database" sh -c '[ "$(cat /proc/1/comm)" = postgres ] && pg_isready -q -h /var/run/postgresql -U postgres'; do
    tries=$((tries + 1))
    [ "$tries" -lt 60 ] || exit 1
    sleep 1
done
docker run --rm --network none --volume "$socket_volume:/var/run/postgresql" \
    --env 'TEST_DATABASE_URL=postgresql+psycopg://postgres@/postgres?host=/var/run/postgresql' \
    "$image" python -m pytest -q "$@"
