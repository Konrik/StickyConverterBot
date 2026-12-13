"""Ubuntu user service updater. Install a reviewed copy outside the writable checkout."""
import fcntl
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
OLD = HOME / "StickyConverterBot"
ROOT = HOME / ".local/share/sticky-deploy"
BUILDS = ROOT / "builds"
LIVE = ROOT / "current"
BACKUPS = ROOT / "backups"
DB = OLD / "data/bot.db"
UNIT = "stickyconverterbot.service"
DROP = HOME / ".config/systemd/user" / (UNIT + ".d") / "60-sticky-deploy.conf"
REPO = "Konrik/StickyConverterBot"
URL = "https://github.com/" + REPO + ".git"
API = "https://api.github.com/repos/" + REPO
RUNTIME = ["bot", "main.py", "requirements.txt", "requirements-server.txt"]
STARTED = time.monotonic()


def run(*args, cwd=ROOT, timeout=90):
    return subprocess.check_output(args, cwd=cwd, text=True, timeout=timeout).strip()


def git(*args):
    return run("git", "--git-dir", ROOT / "mirror.git", *args)


def ctl(*args):
    return run("systemctl", "--user", *args, UNIT, timeout=150)


def head():
    sha = git("ls-remote", "--exit-code", URL, "refs/heads/main").split()[0]
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Bad main ref")
    return sha


def verification(sha):
    uri = API + "/actions/workflows/verify.yml/runs?branch=main&event=push&head_sha=" + sha
    with urllib.request.urlopen(uri, timeout=20) as response:
        runs = json.load(response)["workflow_runs"]
    for item in runs:
        if (item["head_sha"] == sha and item["head_branch"] == "main" and item["event"] == "push"
                and item["head_repository"]["full_name"] == REPO):
            return item["conclusion"] if item["status"] == "completed" else None
    return None


def swap(target):
    link = ROOT / "current.next"
    link.unlink(missing_ok=True)
    link.symlink_to(target)
    link.replace(LIVE)


def copy_db(source, destination):
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(destination) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("SQLite integrity check failed")
    src.close()
    dst.close()


def message(text):
    from dotenv import dotenv_values
    from urllib.parse import urlencode
    conf = dotenv_values(OLD / ".env")
    uid = conf.get("ADMIN_USER_ID")
    if not uid or not uid.isdecimal():
        return
    env = shlex.split(ctl("show", "-p", "Environment", "--value"))
    proxy = next((v.split("=", 1)[1] for v in env if v.startswith("TG_PROXY=")), None)
    token = conf["BOT_TOKEN"]
    if not re.fullmatch(r"[0-9]+:[\w-]+", token, re.ASCII):
        raise ValueError("Invalid bot configuration")
    # Keep bot token and proxy out of the command line and journal.
    settings = [f'url = "https://api.telegram.org/bot{token}/sendMessage"']
    if proxy:
        settings.append("proxy = " + json.dumps(proxy.replace("socks5://", "socks5h://")))
    body = urlencode({"chat_id": uid, "text": text, "disable_web_page_preview": "true"})
    settings.append("data = " + json.dumps(body))
    result = subprocess.run(
        ["curl", "-q", "--silent", "--fail", "--max-time", "25", "--config", "-"],
        input="\n".join(settings) + "\n", text=True, capture_output=True, timeout=30, check=True,
    )
    if not json.loads(result.stdout).get("ok"):
        raise RuntimeError("Telegram did not accept the admin notice")


def notify(sha, text):
    print(sha[:8], text, flush=True)
    try:
        url = "https://github.com/" + REPO + "/commit/" + sha
        message(f"Sticky · {text}\n{url}")
    except Exception as exc:
        print("Admin notification failed:", type(exc).__name__)


def build(sha):
    folder = Path(tempfile.mkdtemp(prefix=sha[:10] + "-", dir=BUILDS))
    print("Preparing", folder.name, flush=True)
    try:
        run("git", "clone", "--quiet", "--no-checkout", "--branch", "verified", ROOT / "mirror.git", folder)
        run("git", "checkout", "--quiet", "--detach", sha, cwd=folder)
        # Keep installs independent. Do not attach production data during tests.
        py = folder / ".venv/bin/python"
        run("/usr/bin/python3", "-m", "venv", ".venv", cwd=folder)
        for binary in ("ffmpeg", "ffprobe", "curl"):
            if not shutil.which(binary):
                raise RuntimeError("Missing " + binary)
        run(py, "-m", "pip", "install", "--disable-pip-version-check", "--quiet",
            "-r", "requirements-server.txt", cwd=folder, timeout=480)
        run(py, "-m", "pip", "check", cwd=folder)
        run(py, "-B", "-m", "unittest", "discover", "-s", "tests", cwd=folder, timeout=300)
        run(py, "-B", "-c", "import main, aiohttp_socks, socksio", cwd=folder)
        (folder / ".env").symlink_to(OLD / ".env")
        (folder / "data").symlink_to(OLD / "data")
        (folder / ".revision").write_text("STICKY_REVISION=" + sha + "\n")
        return folder
    except Exception:
        discard(folder)
        raise


def discard(folder):
    if (folder.parent != BUILDS or folder.is_symlink() or folder == LIVE.resolve()
            or not re.fullmatch(r"[0-9a-f]{10}-[a-z0-9_]{8}", folder.name)):
        raise ValueError("Unexpected build path")
    # Only disposable build files. Never traverse linked state.
    for name in (".env", "data"):
        if (folder / name).is_symlink():
            (folder / name).unlink()
    shutil.rmtree(folder)


def activate(sha, folder):
    previous = LIVE.resolve() if LIVE.is_symlink() else None
    if bool(previous) != DROP.exists():
        raise RuntimeError("Unexpected service override")
    if ctl("is-active") != "active":
        raise RuntimeError("Service manually stopped")
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    backup = BACKUPS / f"{stamp}-{sha[:8]}.db"
    stopped = swapped = False
    try:
        ctl("stop")
        stopped = True
        copy_db(DB, backup)
        swap(folder)
        swapped = True
        if not previous:
            DROP.parent.mkdir(parents=True, exist_ok=True)
            with DROP.open("x") as dest:
                dest.write((ROOT / "override.conf").read_text())
            run("systemctl", "--user", "daemon-reload")
        ctl("start")  # Type=notify waits for an actual getUpdates response.
    except Exception:
        if stopped:
            if swapped:
                ctl("stop")
                if previous:
                    swap(previous)
                else:
                    DROP.unlink(missing_ok=True)
                    LIVE.unlink()
                    run("systemctl", "--user", "daemon-reload")
                # A failed startup can already have run schema migrations.
                copy_db(DB, backup.with_suffix(".failed.db"))
                copy_db(backup, DB)
            subprocess.run(["systemctl", "--user", "reset-failed", UNIT], check=False)
            ctl("start")
        raise


def cleanup():
    ordered = sorted((p for p in BUILDS.iterdir() if (p / ".revision").exists()),
                     key=lambda p: (p / ".revision").stat().st_mtime, reverse=True)
    for folder in ordered[3:]:
        if folder != LIVE.resolve():
            discard(folder)
    for backup in sorted(BACKUPS.glob("20??????-??????-????????.db"))[:-14]:
        backup.unlink()


def update():
    from dotenv import dotenv_values
    if (OLD / dotenv_values(OLD / ".env").get("DB_PATH", "data/bot.db")).resolve() != DB or not DB.is_file():
        raise RuntimeError("Unexpected database path")
    sha = head()
    if LIVE.is_symlink():
        active = run("git", "rev-parse", "HEAD", cwd=LIVE)
        if active == sha:
            print("Already current", sha[:8])
            return
    else:
        active = None
    if (ROOT / "skipped").exists() and (ROOT / "skipped").read_text() == sha + ":" + str(active):
        return
    failed = ROOT / "failed"
    if failed.exists() and failed.read_text() == sha:
        return
    result = verification(sha)
    if not result:
        print("Waiting for CI", sha[:8])
        return
    if result != "success":
        marker = ROOT / "ci-failure"
        if not marker.exists() or marker.read_text() != sha:
            notify(sha, "⚠️ Проверки GitHub не прошли. Версия бота сохранена.")
            marker.write_text(sha)
        return
    git("fetch", "--quiet", "--no-tags", URL, "refs/heads/main")
    if git("rev-parse", "FETCH_HEAD") != sha:
        return
    git("update-ref", "refs/heads/verified", sha)
    if active and not git("diff", "--name-only", active, sha, "--", *RUNTIME):
        (ROOT / "skipped").write_text(sha + ":" + active)
        print("No runtime changes", sha[:8])
        return
    stage = "подготовка"
    try:
        folder = build(sha)
        if head() != sha or verification(sha) != "success":
            discard(folder)
            return
        version = run(folder / ".venv/bin/python", "-B", "-c",
                      "from bot import __version__; print(__version__)", cwd=folder)
        stage = "запуск"
        activate(sha, folder)
    except Exception:
        failed.write_text(sha)
        status = "нужна проверка службы"
        try:
            if ctl("is-active") == "active":
                status = "работает предыдущая версия"
        except Exception:
            pass
        notify(sha, f"⚠️ Обновление не удалось ({stage}), {status}.")
        raise
    failed.unlink(missing_ok=True)
    notify(sha, f"✅ Версия {version} запущена · main · {sha[:8]} · {int(time.monotonic()-STARTED)} с")
    cleanup()


if __name__ == "__main__":
    os.umask(0o077)
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        update()
