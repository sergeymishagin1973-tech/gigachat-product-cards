"""Один товар → один ответ модели, с повтором, если ответ не JSON.

Зачем: на скудных фактах (2–3 поля) GigaChat иногда отвечает обычным
текстом вместо JSON. Тогда мы отправляем модели её же ответ и короткое
требование переделать — на второй попытке почти всегда получаем JSON.
"""

from __future__ import annotations

from . import checks, facts, prompt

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
    fact_text = facts.card_to_text(card)
    msgs = [{"role": "system", "content": prompt.SYSTEM},
            {"role": "user", "content": p}]

    last_err: Exception | None = None
    last_raw = ""
    last_ans: dict | None = None
    for attempt in range(attempts):
        raw = client.chat(
            msgs,
            temperature=temperature if attempt == 0 else min(temperature, 0.2),
            max_tokens=1600,
        )
        try:
            ans = prompt.normalize_answer(prompt.parse_json(raw))
        except ValueError as e:
            last_err = e
            last_raw = raw or ""
            # показать модели её ответ и попросить переделать
            msgs = msgs + [
                {"role": "assistant", "content": raw or "(пустой ответ)"},
                {"role": "user", "content": REPAIR},
            ]
            continue

        # JSON получился, но длина полей вне рамок — просим переделать
        fix = _fix_request(ans, min_desc, max_desc, max_title, min_bullets, max_bullets,
                           fact_text)
        if not fix or attempt == attempts - 1:
            return ans
        last_ans = ans
        msgs = msgs + [
            {"role": "assistant", "content": raw or "(пустой ответ)"},
            {"role": "user", "content": fix},
        ]

    if last_ans is not None:
        return last_ans

    snippet = " ".join(last_raw.split())[:300]
    raise ValueError(
        f"модель не вернула JSON за {attempts} попытки ({last_err}). "
        f"Ответ модели: «{snippet}»"
    )


def _answer_text(ans: dict) -> str:
    return " ".join([ans.get("title") or "", ans.get("description") or ""]
                    + list(ans.get("bullets") or []))


def _fix_request(ans: dict, min_desc: int, max_desc: int, max_title: int,
                 min_bullets: int, max_bullets: int, fact_text: str = "") -> str:
    """Замечание модели, если ответ нарушает правила. Пустая строка — всё хорошо."""
    asks = []
    n = len(ans.get("description") or "")
    if n < min_desc:
        asks.append(f"описание {n} знаков, а нужно от {min_desc} до {max_desc} — расширь описание: "
                    "опиши те же факты подробнее и отдельными предложениями "
                    "(«Материал — сталь», «Цвет — чёрный», «Размер — 13 см»), "
                    "новых фактов и оценок не добавляй")
    elif n > max_desc:
        asks.append(f"описание {n} знаков, а нужно от {min_desc} до {max_desc} — сократи")
    t = len(ans.get("title") or "")
    if t > max_title:
        asks.append(f"заголовок {t} знаков, а нужно до {max_title} — сократи")
    nb = len(ans.get("bullets") or [])
    if nb < min_bullets:
        asks.append(f"буллетов {nb}, а нужно от {min_bullets} до {max_bullets}")
    elif nb > max_bullets:
        asks.append(f"буллетов {nb}, а нужно от {min_bullets} до {max_bullets}")
    text = _answer_text(ans)
    bl = checks.find_blacklist(text)
    if bl:
        asks.append("убери рекламные и оценочные слова: " + ", ".join(bl)
                    + " — замени их нейтральным описанием фактов")
    if fact_text:
        ev = checks.eval_hits(text, fact_text)
        if ev:
            asks.append("убери оценочные слова, которых нет в фактах: " + ", ".join(ev)
                        + " — замени тем же фактом без оценки")
        nums = checks.number_violations(text, fact_text)
        if nums:
            asks.append("чисел " + ", ".join(nums) + " нет в фактах — убери их, "
                        "используй только числа из списка фактов")
    if not asks:
        return ""
    return ("Поправь ответ: " + "; ".join(asks) +
            '. Верни только JSON в том же формате: '
            '{"title": "...", "description": "...", "bullets": ["...", "..."]}')
