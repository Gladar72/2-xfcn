"""Read-only production checks. No token, recipient, message or response body in logs."""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.telegram.org"
HOOK = "https://mesto-go.ru/api/telegram/webhook"
LEGACY = "https://tg.mesto-go.ru/api/telegram/webhook"
ROOT = Path("/opt/mesto")
COMPOSE = ["sudo", "docker", "compose", "--env-file", str(ROOT / ".env"),
           "-f", str(ROOT / "app/deploy/yandex/docker-compose.yml")]


def config():
    return dict(line.split("=", 1) for line in (ROOT / ".env").read_text().splitlines()
                if "=" in line and not line.startswith("#"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read(method):
    if method not in ("getMe", "getWebhookInfo", "getChatMenuButton"):
        raise ValueError("read-only")
    token = config()["TELEGRAM_BOT_TOKEN"]
    op = urllib.request.build_opener(NoRedirect)
    for attempt in range(3):
        try:
            with op.open(f"{API}/bot{token}/{method}", timeout=12) as res:
                data = json.load(res)
                if data.get("ok"):
                    return data["result"]
        except urllib.error.HTTPError as e:
            print("direct", method, "HTTP", e.code, flush=True)
            if e.code < 500:
                break
        except Exception as e:
            print("direct", method, type(e).__name__, flush=True)
        if attempt < 2:
            time.sleep(2)
    raise RuntimeError("API unreachable")


def container(require_direct=False):
    script = """
    (async()=>{
      const env=process.env;
      if(process.argv[1]==='direct' && env.TELEGRAM_API_ROOT!=='https://api.telegram.org') throw Error();
      const res=await fetch('https://api.telegram.org/bot'+env.TELEGRAM_BOT_TOKEN+'/getMe',
          {redirect:'error', signal: AbortSignal.timeout(15000)});
      const data=await res.json();
      if(!res.ok || !data.ok || data.result.username.toLowerCase()!=='mesto_people_bot') throw Error();
    })().catch(()=>process.exit(1))
    """
    cmd = COMPOSE + ["exec", "-T", "app", "node", "-e", script, "direct" if require_direct else "probe"]
    return subprocess.run(cmd, timeout=25, capture_output=True).returncode == 0


def check(require_direct=False):
    ok = container(require_direct)
    print("container direct getMe", "OK" if ok else "FAILED", flush=True)
    if read("getMe")["username"].lower() != "mesto_people_bot":
        raise RuntimeError("bot mismatch")
    print("host direct getMe OK", flush=True)
    info = read("getWebhookInfo")
    route = {HOOK: "direct", LEGACY: "relay", "": "none"}.get(info["url"], "other")
    print("webhook", route, "pending", int(info["pending_update_count"]),
          "recent_error", time.time() - info.get("last_error_date", 0) < 3600, flush=True)
    if not ok or (require_direct and route != "direct"):
        raise RuntimeError("route check failed")
    return info


if __name__ == "__main__":
    try:
        check()
    except Exception as exc:
        print("Telegram direct check failed", type(exc).__name__)
        sys.exit(1)
