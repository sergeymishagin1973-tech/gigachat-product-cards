"""Сборка промпта и разбор ответа модели.

Правила написаны как запреты: «нельзя» работает лучше, чем «постарайся».
Все примеры — нейтральные, не про посуду: промпт должен работать на любом каталоге.
"""

from __future__ import annotations

import ast
import json
import re

PROMPT_VERSION = "agent-v1"

SYSTEM = (
    "Ты — редактор карточки товара. Твоя задача — собрать описание только из фактов, "
    "которые тебе даны. Ты не знаешь о товаре ничего, кроме этих фактов. "
    "Отвечай строго в формате JSON, без пояснений и без разметки."
)

TEMPLATE = """\
ФАКТЫ О ТОВАРЕ:
{facts}

ЗАДАНИЕ
Напиши заголовок, описание и буллеты для карточки товара.

ПРАВИЛА
1. Используй ВСЕ факты из списка выше. Каждый факт должен найтись в тексте.
2. Не добавляй ничего, чего нет в фактах: ни свойств, ни материалов, ни свойств применения.
3. Не называй категорию товара, если она не в фактах.
4. Не используй оценочные слова: «отличный», «премиальный», «идеальный», «лучший»,
   «надёжный», «качественный», «маленький», «большой», «удобный», «стильный».
5. Не используй цифры, которых нет в фактах. Все числа — только из списка фактов.
6. Не сравнивай товар с другими и не обещай результата.
7. Если в фактах есть бренд — упомяни его в заголовке. Если бренда нет — не придумывай.
8. Заголовок: до {max_title} знаков, содержит название товара.
9. Описание: сплошной текст от {min_desc} до {max_desc} знаков, 2–4 предложения,
   без списков и без переносов строки.
10. Буллеты: от {min_bullets} до {max_bullets} штук. Каждый — короткая характеристика
    из фактов, без оценки.
11. Пиши на том же языке, что и факты.
12. Не используй markdown, звёздочки, решётки и лапки-кавычки.
13. Если фактов мало — опиши только их. Не отказывайся и не пиши пояснений:
    всегда возвращай JSON, даже если описание получится коротким.

ФОРМАТ ОТВЕТА — только JSON:
{{"title": "...", "description": "...", "bullets": ["...", "..."]}}"""


def build_prompt(card: dict[str, list[str]], min_desc: int = 120, max_desc: int = 200,
                 max_title: int = 60, min_bullets: int = 3, max_bullets: int = 5) -> str:
    facts = "\n".join(f"- {k}: {'; '.join(v)}" for k, v in card.items())
    return TEMPLATE.format(
        facts=facts,
        min_desc=min_desc, max_desc=max_desc, max_title=max_title,
        min_bullets=min_bullets, max_bullets=max_bullets,
    )


def _clean_quotes(s: str) -> str:
    return (s.replace("«", '"').replace("»", '"')
             .replace("“", '"').replace("”", '"').replace("„", '"')
             .replace("’", "'"))


def parse_json(text: str) -> dict:
    """Достаёт JSON из ответа модели: снимает ```json, находит первую { … }.

    Терпит частые вольности: висячую запятую, «ёлочки» вместо кавычек,
    одинарные кавычки (как в словаре Python). Если JSON всё же не разобран —
    в тексте ошибки видно, что именно ответила модель.
    """
    s = (text or "").strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    i, j = s.find("{"), s.rfind("}")
    if i == -1 or j == -1 or j < i:
        raise ValueError("в ответе модели нет JSON: «" + s[:80].replace("\n", " ") + "»")
    chunk = s[i:j + 1]
    clean = _clean_quotes(chunk)
    for candidate in (chunk, re.sub(r",\s*([}\]])", r"\1", chunk),
                      clean, re.sub(r",\s*([}\]])", r"\1", clean)):
        for strict in (True, False):
            # strict=False разрешает переводы строки внутри строки —
            # GigaChat часто переносит текст описания без \n
            try:
                return json.loads(candidate, strict=strict)
            except json.JSONDecodeError:
                continue
    try:
        obj = ast.literal_eval(chunk)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    raise ValueError("в ответе модели битый JSON: «" + chunk[:80].replace("\n", " ") + "»")


def normalize_answer(data: dict) -> dict:
    """Приводит ответ к единому виду и обрезает лишние пробелы."""
    title = str(data.get("title", "")).strip().strip('"').strip("«»")
    desc = str(data.get("description", "")).strip()
    desc = re.sub(r"\s+", " ", desc)
    bullets = data.get("bullets") or []
    if isinstance(bullets, str):
        bullets = [b for b in bullets.split("\n") if b.strip()]
    bullets = [str(b).strip(" -•\t") for b in bullets if str(b).strip()]
    return {"title": title, "description": desc, "bullets": bullets[:6]}
