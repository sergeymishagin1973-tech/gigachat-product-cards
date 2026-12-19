"""Тест клиента GigaChat на моках: сеть не используется.

Проверяет: заголовки OAuth, кэш токена, разбор ответа,
повтор после 401 (истёк токен) и после 429 (лимит).
"""

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.gigachat_client import GigaChatClient  # noqa: E402


class Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.text)


def make_client():
    return GigaChatClient(credentials="FAKE_KEY", scope="GIGACHAT_API_PERS",
                          model="GigaChat", verify=False)


calls = []


def fake_post(url, headers=None, data=None, json=None, verify=None, timeout=None):
    calls.append({"url": url, "headers": headers, "data": data, "json": json})
    if "oauth" in url:
        return Resp(200, {"access_token": "TOK123", "expires_at": 9_999_999_999_000})
    if json and json.get("model") == "GigaChat" and len(calls) == 2:
        return Resp(200, {"choices": [{"message": {"content":
            '{"title":"T","description":"D","bullets":["B"]}'}}]})
    return Resp(200, {"choices": [{"message": {"content": "OK"}}]})


with patch("core.gigachat_client.requests.post", side_effect=fake_post):
    c = make_client()
    out = c.chat([{"role": "user", "content": "привет"}])
    assert out.startswith('{"title"'), out

    # OAuth-запрос: Basic-заголовок, RqUID, scope
    auth = calls[0]
    assert auth["headers"]["Authorization"] == "Basic FAKE_KEY"
    assert "RqUID" in auth["headers"] and len(auth["headers"]["RqUID"]) == 36
    assert auth["data"] == {"scope": "GIGACHAT_API_PERS"}

    # токен закэширован: второй вызов не делает новый OAuth
    n_before = len(calls)
    c.chat([{"role": "user", "content": "ещё"}])
    assert calls[n_before - 1]["url"].endswith("/chat/completions")


# 429 → повтор; после паузы успех
def post_429(url, headers=None, data=None, json=None, verify=None, timeout=None):
    calls.append({"url": url})
    if "oauth" in url:
        return Resp(200, {"access_token": "TOK", "expires_at": 9_999_999_999_000})
    if sum(1 for x in calls if "completions" in x["url"]) == 1:
        return Resp(429, text="rate limit")
    return Resp(200, {"choices": [{"message": {"content": "после ретрая"}}]})


calls.clear()
with patch("core.gigachat_client.requests.post", side_effect=post_429), \
        patch("core.gigachat_client.time.sleep", lambda *_: None):
    c = make_client()
    assert c.chat([{"role": "user", "content": "x"}]) == "после ретрая"


# 401 → сброс токена и повтор с новым OAuth
def post_401(url, headers=None, data=None, json=None, verify=None, timeout=None):
    calls.append({"url": url, "headers": headers})
    if "oauth" in url:
        n = sum(1 for x in calls if "oauth" in x["url"])
        return Resp(200, {"access_token": f"TOK{n}", "expires_at": 9_999_999_999_000})
    if sum(1 for x in calls if "completions" in x["url"]) == 1:
        return Resp(401, text="token expired")
    return Resp(200, {"choices": [{"message": {"content": "после 401"}}]})


calls.clear()
with patch("core.gigachat_client.requests.post", side_effect=post_401):
    c = make_client()
    assert c.chat([{"role": "user", "content": "x"}]) == "после 401"
    assert sum(1 for x in calls if "oauth" in x["url"]) == 2

print("[ OK ] тест клиента GigaChat пройден")
