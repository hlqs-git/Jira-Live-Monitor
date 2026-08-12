#!/usr/bin/env bash
set -euo pipefail

: "${JIRA_EMAIL:?Set JIRA_EMAIL}"
: "${JIRA_TOKEN:?Set JIRA_TOKEN}"
: "${JIRA_CLOUD_ID:?Set JIRA_CLOUD_ID}"
: "${JIRA_SERVICE_DESK_ID:=68}"
: "${JIRA_QUEUE_ID:=172}"

BASE="https://api.atlassian.com/ex/jira/${JIRA_CLOUD_ID}"

echo "== Service desks =="
curl -sS --user "${JIRA_EMAIL}:${JIRA_TOKEN}" \
  --header 'Accept: application/json' \
  "${BASE}/rest/servicedeskapi/servicedesk" | python3 -m json.tool

echo
echo "== Monitored queue =="
curl -sS --user "${JIRA_EMAIL}:${JIRA_TOKEN}" \
  --header 'Accept: application/json' \
  "${BASE}/rest/servicedeskapi/servicedesk/${JIRA_SERVICE_DESK_ID}/queue/${JIRA_QUEUE_ID}/issue" \
  | python3 -m json.tool
