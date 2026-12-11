#!/usr/bin/env bash
# Lab s13: the incident drill. Run it from the repo's top folder, with the observability stack up:
#   docker compose -f compose.yaml -f compose.observability.yaml up -d --build
#
#   bash labs/s13/drill.sh start [SEED]   start traffic from two clients; after a two-minute warm-up, one fault
#                                         begins. The seed picks the fault; without one, a random seed is used.
#   bash labs/s13/drill.sh check          compare labs/s13/incident.json with the drill that ran
#   bash labs/s13/drill.sh stop           end the fault and the traffic
#
# Play fair: find the fault from the dashboard, the traces, the logs and the audit log. Reading this script,
# drill.py or labs/s13/.drill/ tells you the answer, and teaches you nothing.
set -euo pipefail
OB="docker compose -f compose.yaml -f compose.observability.yaml"
WARMUP="${DRILL_WARMUP:-120}"
export DRILL_TZ_OFFSET="$(date +%z)"
mkdir -p labs/s13/.drill
LOG=labs/s13/.drill/compose.log                              # Docker's own progress lines go here
trap 'echo "The drill stopped with an error; see $LOG. Run: bash labs/s13/drill.sh stop" >&2' ERR

case "${1:-}" in
  start)
    SEED="${2:-$RANDOM}"
    rm -f labs/s13/.drill/state.json                         # no check against an earlier run
    $OB run --rm drill revert >/dev/null 2>>"$LOG"           # a clean start: no fault left from an earlier run
    CARDS_FAULT= $OB up -d cards >/dev/null 2>&1
    $OB up -d drill >/dev/null 2>&1
    echo "Drill seed $SEED. Traffic started: Dara's assistant and the bank's reconciliation job."
    echo "Warming up for $WARMUP s, so the dashboard has a normal period to compare with..."
    sleep "$WARMUP"
    FAULT="$($OB run --rm drill pick "$SEED" 2>>"$LOG" | tr -d '\r')"
    case "$FAULT" in
      latency) CARDS_FAULT=slow $OB up -d cards >/dev/null 2>&1 ;;
      errors)  CARDS_FAULT=error $OB up -d cards >/dev/null 2>&1 ;;
      *)       $OB run --rm drill inject "$FAULT" >/dev/null 2>>"$LOG" ;;
    esac
    printf '{"seed": "%s", "injected_at": "%s"}\n' "$SEED" "$(date -u +%Y-%m-%dT%H:%M:%S+00:00)" > labs/s13/.drill/state.json
    echo "The drill is running. Something is about to go wrong. Watch for an alert, then open its runbook."
    ;;
  check)
    $OB run --rm -e DRILL_TZ_OFFSET drill check 2>>"$LOG" || exit $?   # a FAIL is an answer, not an error
    ;;
  stop)
    $OB stop drill >/dev/null 2>&1 && $OB rm -f drill >/dev/null 2>&1 || true
    CARDS_FAULT= $OB up -d cards >/dev/null 2>&1
    $OB run --rm drill revert >/dev/null 2>>"$LOG"
    echo "Drill stopped: traffic ended, no fault left."
    ;;
  *)
    sed -n "2,11p" "$0"
    exit 2
    ;;
esac
