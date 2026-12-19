"""Один товар → один ответ модели, с повтором, если ответ не JSON.

Зачем: на скудных фактах (2–3 поля) GigaChat иногда отвечает обычным
текстом вместо JSON. Тогда мы отправляем модели её же ответ и короткое
требование переделать — на второй попытке почти всегда получаем JSON.
"""

from __future__ import annotations

from . import prompt

REPAIR = (
    "Ответ не распознан. Верни ТОЛЬКО JSON без пояснений, без markdown и без "
    'комментариев: {"title": "...", "description": "...", "bullets": ["...", "..."]}'
)


def ask_model(client, card: dict, *, temperature: float = 0.4,
              min_desc: int = 120, max_desc: int = 200, max_title: int = 60,
              min_bullets: int = 3, max_bullets: int = 5,
              attempts: int = 3) -> dict:
    """Запрос к модели. Возвращает нормализованный ответ {title, description, bullets}."""
    p = prompt.build_prompt(card, min_desc, max_desc, max_title, min_bullets, max_bullets)
    msgs = [{"role": "system", "content": prompt.SYSTEM},
            {"role": "user", "content": p}]

    last_err: Exception | None = None
    last_raw = ""
    for attempt in range(attempts):
        raw = client.chat(
            msgs,
            temperature=temperature if attempt == 0 else min(temperature, 0.2),
            max_tokens=1200,
        )
        try:
            return prompt.normalize_answer(prompt.parse_json(raw))
        except ValueError as e:
            last_err = e
            last_raw = raw or ""
            # показать модели её ответ и попросить переделать
            msgs = msgs + [
                {"role": "assistant", "content": raw or "(пустой ответ)"},
                {"role": "user", "content": REPAIR},
            ]

    snippet = " ".join(last_raw.split())[:140]
    raise ValueError(
        f"модель не вернула JSON за {attempts} попытки ({last_err}). "
        f"Ответ модели: «{snippet}»"
    )
