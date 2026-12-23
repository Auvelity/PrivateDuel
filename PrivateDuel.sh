#!/bin/sh
set -eu
umask 077
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
if ! command -v python3 >/dev/null 2>&1; then
    echo "Private Duel 需要 Python 3.10 或更高版本。请安装发行版的 python3 软件包。" >&2
    exit 1
fi
exec python3 -I -B -X utf8 "$root/tools/linux_launcher.py" "$@"
