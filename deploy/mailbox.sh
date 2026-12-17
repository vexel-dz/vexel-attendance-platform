#!/usr/bin/env bash
# Manage mailboxes on the local docker-mailserver (run on the server, in the project dir).
#
# Usage:
#   ./deploy/mailbox.sh add john@vexel-soft.dz 'Secret123!' [1G]
#   ./deploy/mailbox.sh quota john@vexel-soft.dz 2G
#   ./deploy/mailbox.sh list
#   ./deploy/mailbox.sh del john@vexel-soft.dz
#
# Every mailbox gets 1G by default; pass another size (500M, 2G, 10G...) as the
# last argument of "add", or change it later with "quota".
set -euo pipefail
cd "$(dirname "$0")/.."

CMD="${1:?usage: mailbox.sh add|del|list|quota ...}"

case "$CMD" in
  add)
    MAIL="${2:?email}"; PASS="${3:?password}"; QUOTA="${4:-1G}"
    docker compose exec -T mailserver setup email add "$MAIL" "$PASS"
    docker compose exec -T mailserver setup quota set "$MAIL" "$QUOTA"
    echo "Mailbox $MAIL created with quota $QUOTA"
    ;;
  quota)
    MAIL="${2:?email}"; QUOTA="${3:?quota like 2G}"
    docker compose exec -T mailserver setup quota set "$MAIL" "$QUOTA"
    echo "Quota of $MAIL set to $QUOTA"
    ;;
  del)
    MAIL="${2:?email}"
    docker compose exec -T mailserver setup email del -y "$MAIL"
    echo "Mailbox $MAIL removed"
    ;;
  list)
    docker compose exec -T mailserver setup email list
    docker compose exec -T mailserver setup quota show 2>/dev/null || true
    ;;
  *)
    echo "unknown command: $CMD" >&2
    exit 1
    ;;
esac
