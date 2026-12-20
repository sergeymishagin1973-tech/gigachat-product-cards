"""Четыре барьера против выдумок.

1. Чёрный список  — рекламные штампы и вставки служебных слов.
2. Оценки         — прилагательные, которых нет в фактах.
3. Числа          — цифры, которых нет в исходной таблице.
4. Дословность    — ключевая фраза обязана быть подстрокой текста.
"""

from __future__ import annotations

import re

from .facts import norm_text, words_of

BLACKLIST_DEFAULT = [
    "категория:", "категория ", "популярная", "популярный", "хит продаж",
    "лучший", "лучшая", "идеальный", "идеально", "премиальный", "премиум",
    "эксклюзивный", "уникальный", "непревзойдённый", "высокое качество",
    "отличный", "качественный", "гарантия", "дешевый", "дешёвый", "скидка",
    "рекомендуем", "наша компания", "мы предлагаем",
]

# оценки, которые модель любит добавлять без опоры в фактах
EVAL_WORDS = {
    "большой", "большая", "большое", "большие", "огромный", "огромная",
    "маленький", "маленькая", "маленькое", "миниатюрный", "компактный",
    "компактная", "удобный", "удобная", "удобное", "стильный", "стильная",
    "красивый", "красивая", "современный", "современная", "надёжный",
    "надежный", "прочный", "долговечный", "практичный", "мягкий", "жёсткий",
    "легкий", "лёгкий", "тяжёлый", "тяжелый", "тонкий", "толстый",
    "высококачественный", "высококачественная", "высококачественное",
    "высококачественной", "высококачественного", "высококачественные",
    "матовый", "матовая", "матовое", "матовой", "матового",
    "удобен", "удобна", "удобны", "удобно", "удобство", "удобства", "удобству", "удобством",
    "надёжность", "надежность", "надёжности", "надежности", "надёжностью", "надежностью",
    "функциональный", "функциональная", "функциональное", "функциональной",
    "функциональность", "функциональности",
    "универсальность", "универсальности", "универсальный", "универсальная", "универсальное",
    "быстрый", "быстрая", "быстрое", "быстрые", "быстрого", "быстрым", "быстро",
    "легко", "износостойкий", "износостойкая", "износостойкое", "износостойкие", "износостойкой",
    "эргономичный", "эргономичная", "эргономичное", "эргономичные", "эргономичной",
    "практичность", "практичности", "долговечность", "долговечности",
}

# прилагательные, которых может не быть в фактах: окончания для проверки
ADJ_END = ("ый", "ий", "ая", "яя", "ые", "ых", "ым", "ими", "ую", "ого", "ому", "ой", "ей")

# основа прилагательного («удобн-», «прочн-», «натуральн-»): без неё не отличить
# прилагательное от существительного в косвенном падеже («конструкцией», «содержимого»)
ADJ_STEM_END = ("н", "ск", "ов", "ев", "ив", "чив", "лив", "ист", "ат", "ят",
                "енн", "онн", "оват", "еват", "л")

# слова-связки: не прилагательные, хотя и похожи на них
NEUTRAL = {
    "изделие", "изделия", "изделию", "изделием", "изделии",
    "изделий", "изделиям", "изделиями", "изделиях",
    "покрытие", "покрытия", "покрытию", "покрытием", "покрытии",
    "модель", "модели", "моделью", "товар", "товара", "товару", "товаром",
    "продукт", "продукта", "вариант", "варианта", "серия", "серии",
    "исполнение", "исполнении", "назначение", "назначения",
    "применение", "применения", "материал", "материала", "материалы",
    "цвет", "цвета", "размер", "размера", "форма", "формы",
    "объём", "объем", "объёма", "объема", "вес", "веса", "длина", "длины",
    "ширина", "ширины", "высота", "высоты", "диаметр", "диаметра",
    "длиной", "длину", "длине", "длинами",
    "количество", "количества", "количество предметов", "комплектация",
    "комплектации", "характеристики", "характеристика",
}

NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def stem4(w: str) -> str:
    return norm_text(w)[:4]


def _word_stem(entry: str) -> str:
    """Основа словарной статьи: «качественный» → «качествен», чтобы ловить и
    «качественной», «качественная». Составные статьи и знаки не трогаем."""
    if " " in entry or not entry.isalpha() or len(entry) < 6:
        return ""
    return entry[:-2]


def find_blacklist(text: str, blacklist: list[str] | None = None) -> list[str]:
    low = norm_text(text)
    out = set()
    for raw in (blacklist or BLACKLIST_DEFAULT):
        b = norm_text(raw).strip()
        if not b:
            continue
        if b in low:
            out.add(raw)
            continue
        stem = _word_stem(b)
        # слово с той же основой, но в другом падеже: «качественной стали»
        if stem and re.search(rf"(?<![а-яa-z]){re.escape(stem)}", low):
            out.add(raw)
    return sorted(out)


# причастия и деепричастия — не оценки: «изготовленных», «обеспечивая», «оснащена»
PARTICIPLE_STEM_END = ("нн", "вш", "ющ", "ащ", "ящ", "ем", "им", "в", "учи", "ючи")


def _is_adj_form(w: str) -> bool:
    """Слово похоже на прилагательное: окончание из ADJ_END и основа на -н/-ск/-ов…"""
    for end in ADJ_END:
        if w.endswith(end) and len(w) > len(end) + 1:
            stem = w[:-len(end)]
            if stem.endswith(PARTICIPLE_STEM_END):
                return False
            return stem.endswith(ADJ_STEM_END)
    return False


def eval_hits(text: str, fact_text: str) -> list[str]:
    """Оценочные прилагательные, которых нет в фактах (по основе из 4 букв)."""
    facts = set(words_of(norm_text(fact_text)))
    fact_stems = {w[:4] for w in facts}
    fact_stems |= {w[:5] for w in facts}
    fact_stems3 = {w[:3] for w in facts if len(w) >= 4}
    out = []
    for w in words_of(text):
        lw = norm_text(w)
        if lw in NEUTRAL or len(lw) < 4:
            continue
        if (_is_adj_form(lw) and lw[:4] not in fact_stems
                and lw[:3] not in fact_stems3):
            out.append(w)
    # словарные оценки — отдельно и точнее
    for w in words_of(text):
        if norm_text(w) in EVAL_WORDS and norm_text(w) not in facts:
            out.append(w)
    return sorted(set(out))


def numbers_in(text: str) -> list[str]:
    return NUM_RE.findall(text)


def _num_variants(fact_text: str) -> set[str]:
    """Все числовые токены фактов в нормализованном виде."""
    out = set()
    for tok in NUM_RE.findall(fact_text):
        t = tok.replace(",", ".")
        out.add(t)
        out.add(t.replace(".", ","))
        # «6.0» == «6»
        try:
            f = float(t)
            if f == int(f):
                out.add(str(int(f)))
        except ValueError:
            pass
    return out


def number_violations(text: str, fact_text: str) -> list[str]:
    known = _num_variants(fact_text)
    bad = []
    for tok in numbers_in(text):
        if tok in known:
            continue
        t = tok.replace(",", ".")
        try:
            f = float(t)
            if str(int(f)) in known or f"{f:g}" in known:
                continue
        except ValueError:
            pass
        bad.append(tok)
    return sorted(set(bad))


def verbatim_hits(keys: list[str], text: str) -> list[str]:
    low = norm_text(text)
    return [k for k in keys if norm_text(k) not in low]


def run_all(text: str, fact_text: str, keys: list[str],
            blacklist: list[str] | None = None) -> dict[str, list[str]]:
    return {
        "blacklist": find_blacklist(text, blacklist),
        "evals": eval_hits(text, fact_text),
        "numbers": number_violations(text, fact_text),
        "keys_missing": verbatim_hits(keys, text),
    }
