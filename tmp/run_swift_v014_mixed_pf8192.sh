#!/usr/bin/env bash
set -euo pipefail

container=llm-v100-alternatives
root=/opt/llm-v100-alternatives/persist
bin=$root/worktrees/lapilli-v014-upgrade/bin/basalt
source=$root/worktrees/lapilli-v014-upgrade
config=$root/tmp/swift-v014-4slot-240k-pf8192.json
runner=$root/artifacts/lapilli-v100/bin/run-lapilli.sh
cache=$root/cache/lapilli-swift-v014-four-history-v4
test=$root/tmp/mixed_four_agent.py
campaign=$root/tmp/four_history_240k_campaign.py
histories=$root/experiments/swift-v014-four-history-v4/resumed.json
result=$root/experiments/swift-v014-four-history-v4/mixed-pf8192.json
unit=llm-v014-swift-mixed-pf8192
run_dir=/tmp/agent-exec-swift-v014-mixed-pf8192
mkdir -p "$run_dir"

restore() {
    rc=$?
    set +e
    sudo lxc exec "$container" -- systemctl stop "$unit" >/dev/null 2>&1
    sudo env LLM_MODE_MAINTENANCE_RELEASE=1 /usr/local/sbin/llm-mode.sh lapilli-swift >"$run_dir/restore.txt" 2>&1
    restore_rc=$?
    sudo /usr/local/sbin/llm-mode.sh --json >"$run_dir/mode-after.json" 2>&1
    mode_rc=$?
    grep -q '"mode":"lapilli-swift"' "$run_dir/mode-after.json"
    mode_match=$?
    grep -q '"healthy":true' "$run_dir/mode-after.json"
    health_match=$?
    printf 'validation_rc=%s restore_rc=%s mode_rc=%s mode_match=%s health_match=%s\n' \
      "$rc" "$restore_rc" "$mode_rc" "$mode_match" "$health_match" >"$run_dir/exit.txt"
    if [ "$rc" -eq 0 ] && { [ "$restore_rc" -ne 0 ] || [ "$mode_rc" -ne 0 ] || [ "$mode_match" -ne 0 ] || [ "$health_match" -ne 0 ]; }; then
        rc=70
    fi
    exit "$rc"
}
trap restore EXIT INT TERM

sudo /usr/local/sbin/llm-mode.sh maintenance >"$run_dir/transition.txt" 2>&1
sudo lxc file push /home/tnick/swift-v014-4slot-240k-pf8192.json "$container"$config
sudo lxc exec "$container" -- systemd-run --unit="$unit" --collect \
  --property=TimeoutStartSec=3h --setenv=LAPILLI_BIN="$bin" \
  --setenv=LAPILLI_SOURCE="$source" --setenv=LAPILLI_CONFIG="$config" \
  --setenv=LAPILLI_CONVERSATION_CACHE_DIR="$cache" "$runner" \
  >>"$run_dir/server-start.txt" 2>&1
ready=0
for _ in $(seq 1 180); do
    if sudo lxc exec "$container" -- bash -c \
      'test -r /etc/llm-lapilli/api-key && key=$(cat /etc/llm-lapilli/api-key) && curl -fsS -H "Authorization: Bearer $key" http://10.60.30.37:8080/v1/models >/dev/null'; then
        ready=1
        break
    fi
    sleep 2
done
test "$ready" -eq 1
sudo lxc file push /home/tnick/mixed_four_agent.py "$container"$test
sudo lxc file push /home/tnick/four_history_240k_campaign.py "$container"$campaign
sudo lxc exec "$container" -- bash -lc \
  "export ROOT='$root' HISTORIES='$histories' OUT='$result' MODEL='lapilli/swift-qwen4-35b-a3b-q8_0-v014-4slot-240k' URL='http://10.60.30.37:8080' PYTHONPATH='$root/tmp'; python3 '$test'" \
  >"$run_dir/mixed.log" 2>&1
sudo lxc exec "$container" -- test -s "$result"
sudo lxc exec "$container" -- grep -q '"semantic_validated": true' "$result"
sudo lxc exec "$container" -- grep -q '"tool_cache_validated": true' "$result"
printf '%s\n' 'mixed-four-agent-pf8192=ok'
