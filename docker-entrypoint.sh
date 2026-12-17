#!/bin/sh
set -eu

if [ "$(id -u)" -eq 0 ]; then
    PUID="${PUID:-$(id -u pricecious)}"
    PGID="${PGID:-$(id -g pricecious)}"
    SHOT_DIR="${SCREENSHOT_DIR:-/app/screenshots}"
    mkdir -p /app/data "$SHOT_DIR"
    chown -R "${PUID}:${PGID}" /app/data "$SHOT_DIR"
    export HOME=/app
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups -- "$@"
fi

exec "$@"
