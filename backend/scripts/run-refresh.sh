#!/bin/sh
# POSIX port of run-refresh.ps1. Usage: run-refresh.sh [chatted|active|all]
# Runs `refresh-all --scope X` then `report`, appends both outputs to
# $LOG_DIR/refresh-YYYY-MM-DD.log, appends one line to $LOG_DIR/alerts.log if either exits
# non-zero, and exits with the worst code. The Python side also POSTs the counts-only webhook
# when ALERT_WEBHOOK_URL is set; the alerts.log line covers Python crashing before it can.
# The log holds counts and reason codes only (report runs without --details).
scope="${1:-active}"
case "$scope" in chatted|active|all) ;; *) echo "usage: $0 [chatted|active|all]" >&2; exit 2 ;; esac

cd "$(dirname "$0")/.." || exit 1
log_dir="${LOG_DIR:-/app/logs}"
mkdir -p "$log_dir" || exit 1
log_file="$log_dir/refresh-$(date +%Y-%m-%d).log"
alert_file="$log_dir/alerts.log"

wlog() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >> "$log_file"; }

# Run one CLI command, append stdout+stderr to the log (and to stdout for `docker logs`),
# return its exit code.
run_cli() {
    wlog "--- python -m app.cli $*"
    out="$(mktemp)"
    python -m app.cli "$@" > "$out" 2>&1
    code=$?
    cat "$out" >> "$log_file"; cat "$out"; rm -f "$out"
    wlog "--- exit code $code"
    return "$code"
}

wlog "run-refresh start (scope=$scope)"
run_cli refresh-all --scope "$scope"; refresh_code=$?
run_cli report; report_code=$?

if [ "$refresh_code" -ne 0 ] || [ "$report_code" -ne 0 ]; then
    line="$(date '+%Y-%m-%dT%H:%M:%S') job=run-refresh scope=$scope refresh_exit=$refresh_code report_exit=$report_code"
    printf '%s\n' "$line" >> "$alert_file"
    wlog "ALERT: $line"
    echo "ALERT: $line" >&2
fi
wlog "run-refresh end (refresh=$refresh_code, report=$report_code)"

[ "$refresh_code" -gt "$report_code" ] && exit "$refresh_code"
exit "$report_code"
