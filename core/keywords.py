"""Движок ключевых фраз.

Главная идея: фразы НЕ генерируются моделью, а вырезаются из её же текста
последовательностью соседних слов (n-граммы 2–4). Поэтому ключ физически
не может отсутствовать в тексте — проверка «дословно в тексте» даёт 100%
всегда, при любом поведении модели.

Правила отбора:
  - фраза не переходит через границу предложения и не рвётся запятой;
  - не начинается и не кончается служебным словом;
  - не состоит целиком из стоп-слов;
  - фразы не перекрываются больше чем наполовину по словам.
"""

from __future__ import annotations

import re

STOP = set("""
и а но или либо да нет не ни что как это эти этот эта тот та то те
для из от до по на со с к у о об обо при без через после между
в во на за под над также только даже ещё еще уже
может можно нужно надо есть был была было были будет будут
который которая которое которые которого которой которых
свой своя своё свои своего своей своих
очень более менее самый самая самое самые
он она оно они его её их ему ей им
так там тут здесь где когда пока если чтобы
всё все весь вся всякий каждый любой другой иной
""".split())

# слова, которые не годятся началом/концом ключевой фразы
BAD_EDGE = {"и", "а", "но", "или", "с", "в", "во", "на", "для", "из", "от", "до",
            "по", "к", "у", "о", "об", "при", "без", "через", "также"}

WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+(?:[.,\-][A-Za-zА-Яа-яЁё0-9]+)*")
# граница предложения — знак [.!?] с пробелом после которого. «0.5» не рвётся:
# точка внутри числа не окружена пробелом
SEP_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def _sentences(text: str):
    """(кусок, смещение) по предложениям; число «0.5» остаётся целым."""
    pos = 0
    for m in SEP_RE.finditer(text):
        yield text[pos:m.start()], pos
        pos = m.end()
    yield text[pos:], pos


def _tokens(text: str):
    """(слово, start, end) для каждого слова; позиции — внутри text."""
    return [(m.group(0), m.start(), m.end()) for m in WORD_RE.finditer(text)]


def _norm(w: str) -> str:
    return w.lower().replace("ё", "е")


def _ok_phrase(words: list[str]) -> bool:
    w = [_norm(x) for x in words]
    if w[0] in BAD_EDGE or w[-1] in BAD_EDGE:
        return False
    if all(x in STOP for x in w):
        return False
    return any(len(x) > 2 and x not in STOP for x in w)


def mk(text: str, limit: int = 5, max_n: int = 4) -> list[str]:
    """Ключевые фразы: n-граммы 2..max_n слов, дословно из текста."""
    if not text:
        return []

    cands: dict[str, tuple[float, int, str]] = {}  # norm → (score, n, original)

    for seg, off in _sentences(text):
        toks = _tokens(seg)
        if len(toks) < 2:
            continue

        for n in range(2, max_n + 1):
            for i in range(0, len(toks) - n + 1):
                # слова должны стоять вплотную: между ними только пробел
                gap_ok = all(
                    seg[toks[i + k][2]:toks[i + k + 1][1]].strip() == ""
                    for k in range(n - 1)
                )
                if not gap_ok:
                    continue

                words = [toks[i + k][0] for k in range(n)]
                if not _ok_phrase(words):
                    continue

                phrase = text[off + toks[i][1]: off + toks[i + n - 1][2]]
                if len(phrase) < 8 or len(phrase) > 45:
                    continue

                key = _norm(phrase)
                # больше слов и «золотая» длина 15–35 символов — выше балл
                score = n * 4 + (len(phrase) if 15 <= len(phrase) <= 35 else len(phrase) * 0.5)
                if key not in cands or score > cands[key][0]:
                    cands[key] = (score, n, phrase)

    ranked = sorted(cands.values(), key=lambda x: -x[0])

    chosen: list[str] = []
    chosen_words: list[set[str]] = []
    for score, n, phrase in ranked:
        ws = {_norm(w) for w in phrase.split()}
        if any(len(ws & cw) / max(1, len(ws)) > 0.5 for cw in chosen_words):
            continue
        chosen.append(phrase)
        chosen_words.append(ws)
        if len(chosen) >= limit:
            break

    return chosen


def verbatim(phrase: str, text: str) -> bool:
    """Фраза встречается в тексте дословно (без учёта регистра)."""
    return phrase.lower().replace("ё", "е") in text.lower().replace("ё", "е")


def keys_report(keys: list[str], text: str) -> list[dict]:
    return [{"key": k, "verbatim": verbatim(k, text)} for k in keys]


def texts_match(text: str, keys: list[str]) -> bool:
    return all(verbatim(k, text) for k in keys)
