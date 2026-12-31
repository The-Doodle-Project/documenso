#!/usr/bin/env bash
#
# check-db-volumes.sh - list TDPdf Signing database volumes that no running container uses, such as
# one left on a host after a failover. It only reports; it removes nothing.
#
#   sudo ./backup/check-db-volumes.sh
#
# Exit 0: none. Exit 1: each is listed. Exit 2: docker did not answer.

set -euo pipefail

status=0
volumes="$(docker volume ls -q --filter name=documenso-db)" || exit 2
for volume in $volumes; do
  [[ "$volume" == *documenso-db* ]] || continue # the stand-in in the tests lists every volume
  running="$(docker ps -q --filter "volume=${volume}")" || exit 2
  if [[ -z "$running" ]]; then
    echo "UNUSED ${volume}"
    status=1
  fi
done
exit "$status"
