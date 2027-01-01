#!/usr/bin/env bash
#
# check-installed.sh - are the files install-restic.sh put on this host the ones in this checkout?
# A change to backup/ reaches the host only when the installer is run again. Read-only.
#
#   sudo ./backup/check-installed.sh
#
# Exit 0: all match. Exit 1: each file that differs or is missing is listed.

set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="${ROOT_DIR:-}" # for tests: a folder that stands in for /
status=0

check() {
  local source="${SRC_DIR}/$1" target="$2"
  if [[ ! -f "${ROOT_DIR}${target}" ]]; then
    echo "MISSING ${target}"
    status=1
  elif ! cmp -s "$source" "${ROOT_DIR}${target}"; then
    echo "DIFFERS ${target}"
    status=1
  fi
}

# The same files as install-restic.sh; tests/backup/test_host_checks.py fails when the two lists differ.
check lib-otlp.sh                /usr/local/lib/doodlessd-backup/lib-otlp.sh
check doodlessd-backup.sh        /usr/local/sbin/doodlessd-backup.sh
check doodlessd-prune.sh         /usr/local/sbin/doodlessd-prune.sh
check doodlessd-backup-failed.sh /usr/local/sbin/doodlessd-backup-failed.sh
check restore-rehearsal.sh       /usr/local/sbin/doodlessd-restore-rehearsal.sh
for unit in doodlessd-backup.service doodlessd-backup.timer doodlessd-prune.service doodlessd-prune.timer \
  doodlessd-backup-failed@.service doodlessd-restore-rehearsal.service doodlessd-restore-rehearsal.timer \
  doodlessd-backup.service.d/10-documenso-prune.conf; do
  check "systemd/${unit}" "/etc/systemd/system/${unit}"
done

exit "$status"
