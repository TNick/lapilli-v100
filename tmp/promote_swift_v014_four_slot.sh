#!/usr/bin/env bash
set -euo pipefail

container=llm-v100-alternatives
dropin=/etc/systemd/system/llm-lapilli-swift.service.d/10-four-slot.conf
config=/etc/llm-lapilli/swift-qwen4-q8-external-mtp-256k-4slot.json
cache=/opt/llm-v100-alternatives/persist/cache/lapilli-swift-four-slot
stamp=$(date -u +%Y%m%d-%H%M%S)
rollback=/etc/llm-lapilli/rollback/swift-four-slot-$stamp

test "$(id -u)" -eq 0
test -r /home/tnick/swift-v014-4slot-240k-pf8192.json
lxc exec "$container" -- install -d -m 0700 -o root -g root "$rollback"
lxc exec "$container" -- cp -a /etc/systemd/system/llm-lapilli-swift.service \
  "$rollback/llm-lapilli-swift.service"
lxc exec "$container" -- cp -a /etc/llm-lapilli/swift-qwen4-q8-external-mtp-256k.json \
  "$rollback/swift-qwen4-q8-external-mtp-256k.json"
lxc exec "$container" -- sh -c \
  "if [ -e '$dropin' ]; then cp -a '$dropin' '$rollback/10-four-slot.conf'; fi"

lxc exec "$container" -- rm -f /tmp/swift-v014-4slot-240k-pf8192.json
lxc file push /home/tnick/swift-v014-4slot-240k-pf8192.json \
  "$container"/tmp/swift-v014-4slot-240k-pf8192.json
lxc exec "$container" -- install -m 0644 \
  /tmp/swift-v014-4slot-240k-pf8192.json "$config"
lxc exec "$container" -- python3 - "$config" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    value = json.load(handle)
value["models"][0]["alias"] = "lapilli/swift-qwen4-35b-a3b-q8_0-v100-256k"
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump(value, handle, indent=2)
    handle.write("\n")
assert value["engine"]["prefill"] == "auto:8192"
assert value["models"][0]["max-running"] == 4
assert value["models"][0]["max-context"] == 262144
assert value["models"][0]["kv"] == "int8"
PY
lxc exec "$container" -- install -d -m 0700 -o root -g root "$cache"
lxc exec "$container" -- install -d -m 0755 -o root -g root \
  /etc/systemd/system/llm-lapilli-swift.service.d
lxc exec "$container" -- sh -c \
  "printf '%s\\n' '[Service]' 'Environment=' 'Environment=LAPILLI_BIN=/opt/llm-v100-alternatives/persist/worktrees/swift-qwen4-mtp/bin/basalt' 'Environment=LAPILLI_SOURCE=/opt/llm-v100-alternatives/persist/worktrees/swift-qwen4-mtp' 'Environment=LAPILLI_CONFIG=$config' 'Environment=LAPILLI_CONVERSATION_CACHE_DIR=$cache' > '$dropin'"
lxc exec "$container" -- systemctl daemon-reload

if ! env LLM_MODE_MAINTENANCE_RELEASE=1 /usr/local/sbin/llm-mode.sh lapilli-swift; then
    lxc exec "$container" -- rm -f "$dropin" "$config"
    lxc exec "$container" -- systemctl daemon-reload
    env LLM_MODE_MAINTENANCE_RELEASE=1 /usr/local/sbin/llm-mode.sh lapilli-swift || true
    exit 1
fi

ready=0
for _ in $(seq 1 180); do
    if lxc exec "$container" -- sh -c \
      'key=$(cat /etc/llm-lapilli/api-key) && curl -fsS -H "Authorization: Bearer $key" http://10.60.30.37:8080/v1/models >/dev/null'; then
        ready=1
        break
    fi
    sleep 2
done
test "$ready" -eq 1
lxc exec "$container" -- systemctl show llm-lapilli-swift.service \
  -p Environment --value | grep -F "$config" >/dev/null
lxc exec "$container" -- systemctl show llm-lapilli-swift.service \
  -p Environment --value | grep -F "$cache" >/dev/null
printf 'promoted=swift-v014-four-slot-pf8192 rollback=%s\n' "$rollback"
