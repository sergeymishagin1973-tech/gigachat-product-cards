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
9. Описание: сплошной текст от {min_desc} до {max_desc} знаков — это обязательная длина,
   короче {min_desc} знаков нельзя. 2–4 предложения, без списков и без переносов строки.
   Если не хватает длины — подробнее распиши факты (материал, цвет, размер, особенности),
   но не добавляй новых слов.
10. Буллеты: от {min_bullets} до {max_bullets} штук. Каждый — короткая характеристика
    из фактов, без оценки.
11. Пиши на том же языке, что и факты.
12. Не используй markdown, звёздочки, решётки и кавычки-лапки. Внутри текста не должно быть двойных кавычек и переносов строки — весь ответ одной строкой JSON.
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


def _salvage_fields(text: str) -> dict:
    """Достаёт title/description/bullets из битого или обрезанного JSON.

    Модель иногда рвёт ответ (не закрыла скобку, поставила кавычку внутри текста).
    Тогда поля вытаскиваем по ключам, не полагаясь на строгий разбор.
    """
    t = _clean_quotes(text)

    def seg_after(key: str, stops: tuple[str, ...]) -> str:
        i = t.find(f'"{key}"')
        if i == -1:
            i = t.find(key)
        if i == -1:
            return ""
        j = t.find(":", i + len(key))
        if j == -1:
            return ""
        stop = len(t)
        for sk in stops:
            for probe in (f'"{sk}"', sk):
                k = t.find(probe, j + 1)
                if k != -1:
                    stop = min(stop, k)
        seg = t[j + 1:stop].strip().rstrip(",").strip()
        if seg.startswith("{"):
            seg = seg[1:].strip()
        if seg.startswith('"'):
            seg = seg[1:]
        seg = seg.rstrip(",").rstrip("}").strip()
        if seg.endswith('"'):
            seg = seg[:-1]
        return seg.strip()

    title = seg_after("title", ("description", "bullets"))
    desc = seg_after("description", ("bullets",))

    bullets: list[str] = []
    bi = t.find('"bullets"')
    if bi == -1:
        bi = t.find("bullets")
    if bi != -1:
        rest = t[bi:]
        b0 = rest.find("[")
        if b0 != -1:
            body = rest[b0 + 1:]
            b1 = body.rfind("]")
            if b1 != -1:
                body = body[:b1]
            for m in re.finditer(r'"([^"]+)"', body):
                v = m.group(1).strip()
                if v:
                    bullets.append(v)

    if not (title or desc):
        return {}
    out: dict = {"title": title, "description": desc}
    if bullets:
        out["bullets"] = bullets
    return out


def parse_json(text: str) -> dict:
    """Достаёт JSON из ответа модели: снимает ```json, находит первую { … }.

    Терпит вольности GigaChat: висячую запятую, «ёлочки», одинарные кавычки,
    переводы строки внутри строк, лишний текст до и после JSON.
    Если JSON всё же битый или обрезан — поля вытаскиваются по ключам.
    """
    s = (text or "").strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)

    i = s.find("{")
    if i != -1:
        r = s.rfind("}")
        chunk = s[i:r + 1] if r > i else s[i:]
        clean = _clean_quotes(chunk)
        variants = [chunk, re.sub(r",\s*([}\]])", r"\1", chunk),
                    clean, re.sub(r",\s*([}\]])", r"\1", clean)]
        for cand in variants:
            for strict in (True, False):
                try:
                    obj, _ = json.JSONDecoder(strict=strict).raw_decode(cand)
                    if isinstance(obj, dict):
                        return obj
                except json.JSONDecodeError:
                    continue
        try:
            obj = ast.literal_eval(chunk)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

    salv = _salvage_fields(s)
    if salv:
        return salv

    snippet = " ".join(s.split())[:200]
    raise ValueError("в ответе модели нет JSON: «" + snippet + "»")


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
