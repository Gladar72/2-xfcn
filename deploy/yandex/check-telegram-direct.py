"""Read-only production checks. No token, recipient, message or response body in logs."""
import json
import subprocess
import sys
import time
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


def direct(method, in_app=False):
    """Use the same curl as scheduled jobs, or the running app's own Node client."""
    if method not in ("getMe", "getWebhookInfo", "getChatMenuButton"):
        raise ValueError("invalid method")
    if in_app:
        js = """
        (async()=>{
          const method = process.argv[1];
          const r = await fetch('https://api.telegram.org/bot'+process.env.TELEGRAM_BOT_TOKEN+'/'+method,
            {redirect:'error', signal:AbortSignal.timeout(15000), method:'GET'});
          if(!r.ok) process.exit(1);
          process.stdout.write(JSON.stringify(await r.json()));
        })().catch(()=>process.exit(1));
        """
        cmd = COMPOSE + ['exec','-T','app','node','-e',js,method]
        data = b""
    else:
        token = config()["TELEGRAM_BOT_TOKEN"]
        if not token or not all(c.isalnum() or c in '-_:' for c in token):
            raise ValueError("token format")
        cmd = ["curl","-q","-fsS","--max-time","15","--config","-"]
        data = ('url = "' + API + '/bot' + token + '/' + method + '"\n').encode()
    response = subprocess.run(cmd, input=data, capture_output=True, timeout=23)
    if response.returncode:
        print("direct", "app" if in_app else "curl", method, "exit", response.returncode, flush=True)
        raise RuntimeError("API unreachable")
    obj = json.loads(response.stdout)
    if not obj.get("ok"):
        raise RuntimeError("Telegram API rejected request")
    return obj["result"]


def read(method):
    if method not in ("getMe", "getWebhookInfo", "getChatMenuButton"):
        raise ValueError("read-only")
    for attempt in range(2):
        try:
            return direct(method)
        except (RuntimeError, ValueError, subprocess.TimeoutExpired):
            if attempt:
                raise
            time.sleep(2)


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
    if ok:
        app_info = direct("getWebhookInfo", in_app=True)
        print("webhook from app", {HOOK:"direct",LEGACY:"relay","":"none"}.get(app_info["url"],"other"),
              "pending", int(app_info["pending_update_count"]), "recent_error",
              time.time()-app_info.get("last_error_date",0)<3600, flush=True)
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
