# Encrypted Git backups

Backups are off until you configure them. Install [age and age-keygen](https://github.com/FiloSottile/age#installation) alongside Git. Check both tools on the machine that will restore the archive. Keep the key and live stores on private local storage. A mounted drive or a synchronized folder can hold the encrypted archives.

## Make the first copy

Choose an existing destination outside the instance, its repositories and any Git checkout. Choose a new identity filename in a private directory outside the backup destination. Run these commands as the owner.

```sh
root="$HOME/.local/share/memini/local"
dest="$HOME/Archives/Memini"
key="$HOME/.config/memini-recovery/identity"
mkdir -p -m 700 "$dest" "$(dirname "$key")"
memini backup --root "$root" configure --destination "$dest" --identity "$key" --generate-key
memini backup --root "$root" create
memini backup --root "$root" list
memini doctor --local --root "$root"
```

Store an independent recovery copy of the identity in your password manager or a separate protected device. Losing every copy makes the archive unusable. To use one existing native age identity, omit `--generate-key`. Keep permissions at 0600. Neither the command nor the job file prints the key.

The command bundles committed main history, including withdrawn notes. It saves the local port, provider preferences, agent guidance, enabled collectors and optional policy and map settings. It excludes other files, job registrations, gateway profiles, backup settings, the identity and the rebuildable vector database. Keep protected copies of any other settings you need. Stop writers during a snapshot. A detected branch change cancels it. Allow temporary disk space for the plaintext bundles and restore on a trusted local device. Only encrypted output is staged on the destination.

Each archive is decrypted to a temporary directory, compared with the snapshot, unpacked and checked with Git before publication. Keep the local receipt separately to compare SHA-256 if the destination is untrusted. Encryption to a public recipient alone does not establish who created an archive. Only restore trusted archives. The local doctor warns after 36 hours, or if the latest file, identity or checksum cannot be verified.

The defaults are `--keep-daily 7 --keep-monthly 2`. Rotation retains the newest copy for each of the latest seven recorded UTC days and each of the two previous recorded months. A second verified run on the same day can replace that day's earlier copy. Rotation only removes files with matching local receipts and hashes after a successful check. Changing the key, stores or destination starts a separate history. Retain old keys while you need their archives.

## Check and restore

Set `archive` to an archive from the list. Test without a running instance or the original backup settings.

```sh
memini backup --root "$root" verify "$archive"
memini backup restore "$archive" --identity "$key" --check
memini backup restore "$archive" --identity "$key" --to "$HOME/recovered-memory"
memini local --root "$HOME/recovered-memory" status
```

Restore only to a new directory outside the archive folder on a trusted disk. Keep the old copy until you have checked a search, a fetched page and a citation. Historical backups can reintroduce deleted material. Apply any later withdrawals before reconnecting clients, running a provider or exporting. Start only one instance on the saved port. Rebuild the index if needed and configure backups separately.

## Scheduled operation

On macOS, write a private launchd job and review the executable, time and PATH before loading it. Install the CLI at a stable path and regenerate the job after moving it.

```sh
job="$HOME/Library/LaunchAgents/org.memini.archive.plist"
memini backup --root "$root" schedule --hour 3 --minute 15 --output "$job"
plutil -lint "$job"
launchctl bootstrap "gui/$(id -u)" "$job"
```

Unload it with `launchctl bootout "gui/$(id -u)" "$job"` and move the file outside LaunchAgents to prevent loading at login. On Linux, schedule the same `memini backup --root ABSOLUTE_ROOT create` command with a user timer or cron. Include Git, age and age-keygen on the job's PATH. An unavailable folder fails the run. Confirm the latest archive after reconnecting a volume.

## Existing Git stores

Use a separate private settings directory and supply `--raw-repo PATH --wiki-repo PATH` and optionally `--ideas-repo PATH` to configure. Use full, trusted local repositories with an up-to-date main branch. Update mirrors separately before the run. This mode bundles Ideas, Wiki and Raw in that order. It reads no remote credentials. It excludes uncommitted changes, other branches, model files, private settings and databases. Restore produces bare repositories for operator review. It never pushes them or changes any installed service. Keep the deployment's own database and configuration recovery procedures.
