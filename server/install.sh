#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
test "$(id -u)" = 0 || { echo 'Run this reviewed installer as root' >&2; exit 1; }
uploader="$(cat uploader.txt)"
[[ "$uploader" =~ ^[a-z_][a-z0-9_-]*$ ]] || exit 1
id "$uploader" >/dev/null
id fivem-resource-sync >/dev/null
expected="$(cat expected-sync.sha256)"
actual="$(sha256sum /usr/local/bin/fivem-resource-sync | cut -d' ' -f1)"
test "$expected" = "$actual" || { echo 'Synchronizer changed; rebuild the install plan' >&2; exit 1; }
python3 -m py_compile snapshot_store.py cfx-resource-publish fivem-resource-sync
python3 -m json.tool config.json >/dev/null
install -d -o root -g root -m 755 /usr/local/lib/cfx-deploy
install -o root -g root -m 644 snapshot_store.py /usr/local/lib/cfx-deploy/snapshot_store.py
install -o root -g root -m 755 cfx-resource-publish /usr/local/bin/cfx-resource-publish
install -o root -g root -m 644 config.json /etc/cfx-resource-deploy.json
store="$(python3 -c 'import json; print(json.load(open("config.json"))["store"])')"
test -d "$store/releases" && test -L "$store/current"
install -d -o fivem-resource-sync -g fivem-resource-sync -m 755 "$store/overlays"
install -d -o "$uploader" -g fivem-resource-sync -m 2750 /var/lib/cfx-deploy/inbox
sudoers="$(mktemp /etc/sudoers.d/.cfx-deploy.XXXXXXXX)"
trap 'rm -f -- "$sudoers"' EXIT
printf '%s ALL=(fivem-resource-sync) NOPASSWD: /usr/local/bin/cfx-resource-publish ""\n' "$uploader" > "$sudoers"
chmod 440 "$sudoers"
visudo -cf "$sudoers"
cp -a -- /usr/local/bin/fivem-resource-sync "/usr/local/bin/fivem-resource-sync.before-cfx-$actual"
install -o root -g root -m 755 fivem-resource-sync /usr/local/bin/fivem-resource-sync
mv -- "$sudoers" /etc/sudoers.d/cfx-resource-deploy
echo 'Installed pilot publisher and sync overlay integration. No service restarted; no snapshot published.'
