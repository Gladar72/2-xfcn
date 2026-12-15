"""Deliver the server's daily report to its single configured private admin."""
import datetime
import json
import os
import re
import sys
import urllib.request
from zoneinfo import ZoneInfo


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def telegram(method, payload):
    token = os.environ["BOT_TOKEN"]
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise ValueError("token format")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(NoRedirect).open(req, timeout=40) as res:
        data = json.load(res)
    if data.get("ok") is not True:
        raise RuntimeError("request rejected")
    return data["result"]


def validate_recipient():
    admin = os.environ["ADMIN_ID"]
    if not re.fullmatch("[1-9][0-9]*", admin):
        raise ValueError("single administrator required")
    bot = telegram("getMe", {})
    if bot.get("username", "").lower() != "mesto_people_bot":
        raise ValueError("bot mismatch")
    chat = telegram("getChat", {"chat_id": int(admin)})
    if chat["type"] != "private" or chat["id"] != int(admin):
        raise ValueError("chat mismatch")
    return int(admin)


def deliver(report, day):
    if not report.startswith("📊 Место: состояние сервера") or "Всего людей:" not in report or "За сутки" not in report:
        raise ValueError("incomplete report")
    if len(report.encode("utf-16-le")) > 8000:
        raise ValueError("report too long")
    admin = validate_recipient()
    result = telegram("sendMessage", {
        "chat_id": admin, "text": report.rstrip() + "\n\n" + day,
        "reply_markup": {"inline_keyboard": [[{
            "text": "📊 Открыть админ-панель",
            "web_app": {"url": "https://mesto-go.ru/?goto=admin"},
        }]]},
    })
    if result["chat"]["id"] != admin or result["chat"]["type"] != "private" or not result["message_id"]:
        raise RuntimeError("delivery not confirmed")
    print("Telegram принял вечернюю сводку")


if __name__ == "__main__":
    try:
        today = datetime.datetime.now(ZoneInfo("Asia/Yekaterinburg")).date().isoformat()
        if sys.argv[1] == "check":
            validate_recipient()
            print("Бот и личный чат проверены")
        elif sys.argv[1] == "send" and sys.argv[2] == today:
            deliver(sys.stdin.read(), today)
        else:
            raise ValueError("invalid operation or date")
    except Exception as exc:
        # Neither the Telegram response nor exceptions containing a bot URL go to Actions.
        sys.exit("Ошибка личной сводки: " + type(exc).__name__)
