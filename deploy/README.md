# Sticky on Ubuntu

The server checks the public main branch every two minutes with a user-level systemd timer. GitHub Actions runs `verify.yml` on every main push. The server only accepts a successful **push** run from this repository for the exact commit at the head of main. The workflow needs read access and no SSH keys. Protect write access to main as production access.

## Existing installation

This setup assumes Ubuntu, Python 3.10+, git, curl, FFmpeg, FFprobe and a user service called `stickyconverterbot.service`. The original checkout at `~/StickyConverterBot` retains its private `.env`, `data/bot.db`, old code, tools and service settings. The optional `TG_PROXY` environment variable belongs to the systemd service. Telegram, 7TV and TikTok use it. Keep your original directory and virtual environment.

The deployment directory is `~/.local/share/sticky-deploy`. Its installed updater and service files are separate from Git checkouts and require a deliberate installation when deployment logic changes. The bot runs from the `current` link. To inspect the **running** revision, look at `/admin` or run the first command below. Do not run another polling process.

```sh
git -C ~/.local/share/sticky-deploy/current rev-parse HEAD
systemctl --user status stickyconverterbot
systemctl --user list-timers sticky-update.timer
journalctl --user -u sticky-update.service -n 40
```

## Update behavior

1. Compare the deployed revision to main. Changes outside `bot/`, `main.py`, `requirements.txt` and `requirements-server.txt` do not restart the service. Keep this list in sync with new runtime files.
2. After CI passes, prepare a detached checkout and isolated environment. Run dependency checks and tests before linking the live database and environment. Recheck the branch and CI result.
3. Stop polling, back up SQLite, switch the symlink and start the service. systemd expects the first successful Telegram getUpdates response within 75 seconds. Startup failure triggers a switch back and restoration of the pre-start database. Later crashes use normal systemd restart behavior.
4. Notify the configured Telegram admin. Retain up to three recent builds plus the active build and fourteen ordinary database snapshots. Failed migration snapshots are preserved separately. Keep independent off-server backups.

Updates briefly interrupt polling and clear in-memory dialogs and broadcasts. Pause the timer during a long broadcast or planned maintenance. An already running deployment continues even if the timer is paused.

```sh
systemctl --user stop sticky-update.timer
systemctl --user start sticky-update.timer
```

A failed CI run can be re-run on GitHub. After local build or startup failure, inspect the log and fix the issue. A new main commit is checked automatically. To retry the same commit after a fix, move the failure marker aside and start the updater.

```sh
cd ~/.local/share/sticky-deploy
if test -f failed; then mv failed "failed-$(date +%s)"; fi
systemctl --user start sticky-update.service
```

## Installing on a matching host

Review the unit names, directory layout, data path and admin ID first. The host needs user lingering for startup without login. The original service must be active. Run from this repository as the service account. Use a fresh deployment directory.

```sh
set -eu
umask 077
root="$HOME/.local/share/sticky-deploy"
test ! -e "$root"
mkdir -p "$root"/{builds,backups,bin} "$HOME/.config/systemd/user"
git init --bare --quiet "$root/mirror.git"
python3 -m venv "$root/probe-env"
"$root/probe-env/bin/python" -m pip install -r requirements-server.txt
for tool in ffmpeg ffprobe; do
  if test -x "$HOME/StickyConverterBot/.venv/bin/$tool"; then
    ln -s "$HOME/StickyConverterBot/.venv/bin/$tool" "$root/bin/$tool"
  fi
done
install -m 600 deploy/update.py deploy/override.conf "$root/"
install -m 600 deploy/sticky-update.{service,timer} "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user start sticky-update.service
systemctl --user enable --now sticky-update.timer
```
