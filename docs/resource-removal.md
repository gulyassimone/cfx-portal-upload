# Remove a resource from game-01

`cfx-resource-remove` removes one allowlisted resource from the active snapshot.
It runs on the game server as `fivem-resource-sync`, using the fixed
`/etc/cfx-resource-deploy.json` configuration. It does not accept arbitrary paths,
SSH targets, or configuration files. Remote removal is disabled unless the exact resource appears in the server
`removableResources` allowlist. No uploader sudo/SSH permissions are added.

## Install

The server install bundle includes the command. For an existing installation,
an administrator must install **both** reviewed files from the same revision:

```sh
install -o root -g root -m 644 server/snapshot_store.py /usr/local/lib/cfx-deploy/snapshot_store.py
install -o root -g root -m 755 server/cfx-resource-remove /usr/local/bin/cfx-resource-remove
```

This updates tooling only. The existing synchronizer must import
`apply_overlays` from `/usr/local/lib/cfx-deploy/snapshot_store.py`, as in the
standard deployment installation. Do not downgrade that module while deletion
markers are active. Nothing here restarts FiveM or removes a resource.

## Preview and remove

Stop the selected resource through the normal server administration flow and
remove its explicit startup entry if present. Disable its automatic releases
when retiring it permanently: a later explicit deployment can publish it again.
The CLI does not change GitHub settings or stop a running game resource.

Preview is the default and does not write files:

```sh
sudo -u fivem-resource-sync /usr/local/bin/cfx-resource-remove --resource anims
```

The JSON result contains `exists`, the exact relative `path`, and the current
`release` identifier. Use that identifier in the apply command:

```sh
sudo -u fivem-resource-sync /usr/local/bin/cfx-resource-remove \
  --resource anims --apply --confirm anims --expected-release RELEASE_ID
```

`RELEASE_ID` is a placeholder for the preview's numeric value. If any snapshot
changed in between, apply refuses and a new preview is needed. A missing target
or wrong confirmation also leaves the active release unchanged.

Removal uses the existing `.sync-lock`, saves the previous resource, creates a
new complete snapshot, and switches `current`. Other resources are preserved.
The deletion marker prevents the base synchronizer from bringing the resource
back. The command prints a receipt with the removal's `deployment` identifier.
Historical snapshots and backups are retained; this is not disk cleanup.
`restartRequired` means the file change has not been applied to a running FXServer.

## Restore

Use the existing publisher rollback operation with the removal receipt's
`deployment` identifier. For example, on game-01:

```sh
printf '%s\n' '{"operation":"rollback","resource":"anims","deployment":"REMOVAL_ID"}' \
  | sudo -u fivem-resource-sync /usr/local/bin/cfx-resource-publish
```

Replace `REMOVAL_ID` with the numeric receipt value. Rollback restores only that
resource and preserves later unrelated deployments. A stale rollback is refused.
After a new deployment of the removed resource, rolling that deployment back
restores the deletion marker.

## Tests

```sh
python3 -B -m unittest discover -s server
```

The tests use temporary snapshot stores and mocked CLI configuration. They never
connect to game-01 or modify live files.

## Retirement on main

The central CI `remove.yml` caller uses the existing restricted snapshot action.
A first-attempt push or explicit dispatch on `main` with
`ENABLE_RESOURCE_REMOVE=true` prepares a fresh preview and immediately removes
the target using that release identifier. A concurrent snapshot change stops the
operation; it is never retried with a different release. An already missing
resource is a successful no-op. The standalone CLI still defaults to preview.

On the server, install the matching `snapshot_store.py` and
`cfx-resource-publish` revision before enabling the caller. Preserve the existing
configuration and add `"removableResources": ["anims"]` through the infra publisher
plan. Other resources remain ineligible for remote removal. The updated module
retains the deployed preflight permission and path checks.

The `anims` caller must have its ordinary automatic release disabled to prevent
a later push from reinstalling it. Historical receipts and rollback stay available.
