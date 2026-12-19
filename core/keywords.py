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

# предлоги, с которых фраза читается естественно: «из алюминия», «для индукции»
PREP = {"с", "со", "в", "во", "на", "для", "из", "от", "до", "по", "к", "у", "о",
        "об", "при", "без", "через", "под", "над", "между"}

# косвенные падежи прилагательного: фраза, оборванная на них, — обрывок
# («...на индукционной», «...и съёмной»). Именительные («Цвет серебристый») — можно.
OBLIQUE_END = ("ой", "ого", "его", "ому", "ему", "ым", "им", "ыми", "ими", "ую", "юю")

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
    # начало — либо знаменательное слово, либо предлог (тогда за ним идёт слово)
    if w[0] in BAD_EDGE and w[0] not in PREP:
        return False
    if w[0] in PREP and len(w) < 2:
        return False
    if w[-1] in BAD_EDGE:
        return False
    if all(x in STOP for x in w):
        return False
    return any(len(x) > 2 and x not in STOP for x in w)


def _content_stems(words: list[str]) -> set[str]:
    """Основы значимых слов фразы — для отсева смысловых повторов в разных падежах."""
    return {_norm(w)[:5] for w in words
            if len(_norm(w)) > 2 and _norm(w) not in STOP}


def mk(text: str, limit: int = 5, max_n: int = 5) -> list[str]:
    """Ключевые фразы: n-граммы 2..max_n слов, дословно из текста.

    Фразы не перекрывают друг друга по месту в тексте и не повторяют
    друг друга по основам слов — иначе ключи выглядели бы как
    обрывки одного предложения, наложенные один на другой.
    """
    if not text:
        return []

    cands: dict[str, tuple[float, int, str, int, int, int]] = {}
    # norm → (score, n, phrase, № предложения, начало, конец)

    for si, (seg, off) in enumerate(_sentences(text)):
        toks = _tokens(seg)
        if len(toks) < 2:
            continue

        for n in range(2, max_n + 1):
            for i in range(0, len(toks) - n + 1):
                # между словами — только пробел, двоеточие или тире
                # («Материал: нержавеющая сталь»), но не запятая и не конец предложения
                gap_ok = all(
                    seg[toks[i + k][2]:toks[i + k + 1][1]].strip() in ("", ":", "-", "—", "–")
                    for k in range(n - 1)
                )
                if not gap_ok:
                    continue

                words = [toks[i + k][0] for k in range(n)]
                if not _ok_phrase(words):
                    continue
                if len(_content_stems(words)) < 2:
                    continue
                # фраза не должна обрываться на прилагательном или на числе
                # («...индукционной», «...составляет 2,5»)
                if _norm(words[-1]).endswith(OBLIQUE_END):
                    continue
                if words[-1][:1].isdigit() and i + n < len(toks):
                    continue

                phrase = text[off + toks[i][1]: off + toks[i + n - 1][2]]
                if len(phrase) < 8 or len(phrase) > 50:
                    continue

                key = _norm(phrase)
                # длиннее фраза — выше балл (но не бесконечно), плюс вес за слова
                score = n * 5 + min(len(phrase), 45) * 0.9
                # фраза с предлогом в начале читается естественнее
                if _norm(words[0]) in PREP:
                    score += 2
                if key not in cands or score > cands[key][0]:
                    cands[key] = (score, n, phrase, si, i, i + n)

    ranked = sorted(cands.values(), key=lambda x: -x[0])

    # основы слов из названия товара (первое предложение) не считаем повтором:
    # «Керамическая кружка» и «Белая кружка из керамики» — разные фразы
    first_seg = next(_sentences(text))[0] if text else ""
    name_stems = _content_stems(_tokens(first_seg) and
                                [t[0] for t in _tokens(first_seg)] or [])

    chosen: list[str] = []
    chosen_spans: dict[int, list[tuple[int, int]]] = {}
    used_stems: set[str] = set()
    for score, n, phrase, si, a, b in ranked:
        spans = chosen_spans.setdefault(si, [])
        if any(a < cb and ca < b for ca, cb in spans):
            continue
        stems = _content_stems(phrase.split()) - name_stems
        if stems and len(stems & used_stems) / len(stems) >= 0.5:
            continue
        spans.append((a, b))
        used_stems |= stems
        chosen.append(phrase)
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
