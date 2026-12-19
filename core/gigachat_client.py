"""Клиент GigaChat API на чистых requests.

Почему без SDK:
  - меньше зависимостей (только requests),
  - полный контроль над токеном и ретраями,
  - понятно, что происходит на каждом шаге.

Публичный API:
    c = GigaChatClient(credentials=..., scope="GIGACHAT_API_PERS", model="GigaChat")
    text = c.chat(messages, temperature=0.5, max_tokens=1200)
    ids  = c.models()
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

import requests

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"
MODELS_URL = "https://gigachat.devices.sberbank.ru/api/v1/models"

DEFAULT_CERT = Path(__file__).resolve().parent.parent / "certs" / "russian_trusted_root_ca.pem"

# запасной список, если /models по какой-то причине недоступен
FALLBACK_MODELS = ["GigaChat", "GigaChat-Pro", "GigaChat-Max"]


class GigaChatError(RuntimeError):
    """Ошибка API: неверный ключ, лимит запросов, обрыв связи."""


class GigaChatClient:
    def __init__(
        self,
        credentials: str,
        scope: str = "GIGACHAT_API_PERS",
        model: str = "GigaChat",
        verify=True,
        timeout: int = 120,
    ):
        if not credentials or not str(credentials).strip():
            raise GigaChatError("Пустые credentials: нужен Authorization key из консоли GigaChat")
        self.credentials = str(credentials).strip()
        self.scope = scope
        self.model = model
        # verify=True → берём встроенный сертификат Минцифры, если он есть в репозитории
        if verify is True and DEFAULT_CERT.exists():
            verify = str(DEFAULT_CERT)
        self._verify = verify
        self.timeout = timeout
        self._token: str | None = None
        self._expires_at: float = 0.0

    # ── авторизация ──────────────────────────────────────────────────────────

    def _get_token(self) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token

        r = requests.post(
            OAUTH_URL,
            headers={
                "Authorization": f"Basic {self.credentials}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={"scope": self.scope},
            verify=self._verify,
            timeout=60,
        )
        if r.status_code != 200:
            raise GigaChatError(
                f"OAuth {r.status_code}: {r.text[:300]}. "
                "Проверь Authorization key и scope (GIGACHAT_API_PERS / B2B / CORP)."
            )
        data = r.json()
        self._token = data["access_token"]
        exp_ms = data.get("expires_at")
        self._expires_at = (exp_ms / 1000.0) if exp_ms else time.time() + 1800
        return self._token

    # ── чат ──────────────────────────────────────────────────────────────────

    def chat(self, messages: list[dict], temperature: float = 0.5,
             max_tokens: int = 1200, retries: int = 3) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        last = ""
        for attempt in range(retries):
            try:
                r = requests.post(
                    CHAT_URL,
                    headers={
                        "Authorization": f"Bearer {self._get_token()}",
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    json=payload,
                    verify=self._verify,
                    timeout=self.timeout,
                )
            except requests.RequestException as e:
                last = f"сеть: {e}"
                time.sleep(2 ** attempt)
                continue

            if r.status_code == 200:
                return r.json()["choices"][0]["message"]["content"]

            if r.status_code == 401:  # токен истёк — получим новый и повторим
                self._token = None
                self._expires_at = 0.0
                last = f"401: {r.text[:200]}"
                continue

            if r.status_code == 429 or r.status_code >= 500:
                last = f"{r.status_code}: {r.text[:200]}"
                time.sleep(2 ** attempt * 2)
                continue

            raise GigaChatError(f"{r.status_code}: {r.text[:300]}")

        raise GigaChatError(f"не удалось за {retries} попытки: {last}")

    # ── список моделей ───────────────────────────────────────────────────────

    def models(self) -> list[str]:
        try:
            r = requests.get(
                MODELS_URL,
                headers={
                    "Authorization": f"Bearer {self._get_token()}",
                    "Accept": "application/json",
                },
                verify=self._verify,
                timeout=60,
            )
            r.raise_for_status()
            ids = [m["id"] for m in r.json().get("data", [])]
            return ids or FALLBACK_MODELS
        except Exception:
            return FALLBACK_MODELS
