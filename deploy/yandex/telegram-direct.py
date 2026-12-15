"""One explicit, guarded cutover of the existing MESTO bot. No test messages."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import json

probe = runpy.run_path(str(Path(__file__).with_name("check-telegram-direct.py")))
API, HOOK, LEGACY = (probe[k] for k in ("API", "HOOK", "LEGACY"))
ENV = probe["ROOT"] / ".env"


def write_atomic(content):
    with tempfile.NamedTemporaryFile(dir=ENV.parent, delete=False) as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, ENV)


def recreate():
    # Keep the existing image, database, cache, proxy and cron configuration.
    subprocess.run(probe["COMPOSE"] + ["up", "-d", "--no-deps", "--no-build",
                   "--pull", "never", "--force-recreate", "app"],
                   timeout=120, check=True, capture_output=True)
    for _ in range(25):
        try:
            with urllib.request.urlopen("http://127.0.0.1:3000/", timeout=4) as res:
                if res.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError("local app not ready")


def register(env, info):
    fields = {"url": HOOK, "secret_token": env["TELEGRAM_WEBHOOK_SECRET"],
              "drop_pending_updates": "false", "max_connections": info.get("max_connections", 40)}
    if "allowed_updates" in info:
        fields["allowed_updates"] = json.dumps(info["allowed_updates"])
    op = urllib.request.build_opener(probe["NoRedirect"])
    url = API + "/bot" + env["TELEGRAM_BOT_TOKEN"] + "/setWebhook"
    with op.open(url, data=urllib.parse.urlencode(fields).encode(), timeout=20) as res:
        if not json.load(res).get("ok"):
            raise RuntimeError("setWebhook failed")


def main():
    before = ENV.read_bytes()
    env = probe["config"]()
    if (env.get("APP_URL", "").rstrip("/") != "https://mesto-go.ru"
            or not env.get("TELEGRAM_WEBHOOK_SECRET") or not env.get("TELEGRAM_BOT_TOKEN")):
        raise RuntimeError("configuration mismatch")
    info = probe["check"]()
    if info["url"] not in (HOOK, LEGACY, "") or info.get("has_custom_certificate"):
        raise RuntimeError("unexpected webhook")
    # Do not silently deploy an unrelated build.
    docker = ["sudo", "docker"]
    def image(cmd):
        return subprocess.check_output(docker + cmd, timeout=15, stderr=subprocess.DEVNULL).strip()
    if image(["inspect","--format","{{.Image}}","mesto-app-1"]) != image(
            ["image","inspect","--format","{{.Id}}","mesto-app:latest"]):
        raise RuntimeError("tag mismatch")
    fields = {"TELEGRAM_API_ROOT": API, "TELEGRAM_WEBHOOK_URL": HOOK}
    lines = [line for line in before.decode().splitlines() if line.split("=", 1)[0] not in fields]
    after = ("\n".join(lines + [k + "=" + v for k,v in fields.items()]) + "\n").encode()
    if before != ENV.read_bytes():
        raise RuntimeError("concurrent change")
    change = any(env.get(k) != v for k,v in fields.items()) or not probe["container"](True)
    if change:
        print("Applying direct settings to app only", flush=True)
        write_atomic(after)
    try:
        if change:
            recreate()
        if not probe["container"](True):
            raise RuntimeError("app check failed")
        # A request without a secret and without a Telegram update must be rejected.
        op = urllib.request.build_opener(probe["NoRedirect"])
        req = urllib.request.Request(HOOK, data=b"{}", headers={"Content-Type":"application/json"})
        try:
            op.open(req, timeout=18)
        except urllib.error.HTTPError as error:
            if error.code != 401:
                raise
        else:
            raise RuntimeError("unexpected endpoint response")
    except Exception:
        if change and ENV.read_bytes() == after:
            write_atomic(before)
            recreate()
            print("Previous app configuration restored")
        raise
    print("Application ready; protected HTTPS webhook reachable", flush=True)
    # Keep working outbound API if incoming delivery requires a separate retry.
    started = time.time()
    if info["url"] != HOOK:
        register(env, info)
    time.sleep(4)
    for i in range(6):
        result = probe["check"](True)
        if not result["pending_update_count"] and result.get("last_error_date", 0) < started:
            print("Direct Telegram API and webhook configured; queue empty")
            return
        if i < 5:
            time.sleep(6)
    raise RuntimeError("delivery not confirmed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Telegram direct switch incomplete", type(exc).__name__)
        sys.exit(1)
