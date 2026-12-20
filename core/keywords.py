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

# прилагательные в именительном падеже: обрезок фразы на них не кончаем
ADJ_END = ("ый", "ий", "ая", "яя", "ое", "ее", "ые", "ие")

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


def _clause_ranges(seg: str, toks) -> list[tuple[int, int]]:
    """Границы частей предложения: куски между запятыми / точкой с запятой."""
    ranges, start = [], 0
    for k in range(len(toks) - 1):
        gap = seg[toks[k][2]: toks[k + 1][1]]
        if any(c in gap for c in ",;:"):
            ranges.append((start, k + 1))
            start = k + 1
    ranges.append((start, len(toks)))
    return ranges


PHRASE_MAX = 70

# союзы, перед которыми фразу можно закончить: «...с бортиком 2 см» | «и антипригарным покрытием»
CONJ = {"и", "а", "но", "или", "либо", "да"}

# короткие причастия и глаголы-сказуемые: перед предлогом после них фразу не режем
# («Противень ... предназначен» | «для выпечки» — обрывок)
PRED_END = ("ен", "ан", "ян", "ена", "ана", "яна", "ено", "ано", "ены", "аны",
            "ит", "ет", "ут", "ют", "ат", "ят", "ил", "ила", "ило", "или",
            "ется", "ются", "ится", "атся", "ешь", "ится", "ятся")


def _cut_ok(toks, n: int, first_end: int) -> bool:
    """Можно ли закончить фразу на n-м слове.

    Конец части предложения (запятая) — можно всегда. Середину — только перед
    союзом или предлогом: тогда слева остаётся цельная часть («Чайник из стали»,
    «...с бортиком высотой 2 см»), а не половина словосочетания. Сразу после
    сказуемого перед предлогом резать нельзя: «...предназначен» | «для выпечки».
    """
    if n >= first_end:
        return True
    # после сказуемого фразу не режем: «...предназначена» | «для выпечки»,
    # «...обеспечивает» | «и равномерный нагрев»
    if _norm(toks[n - 1][0]).endswith(PRED_END):
        return False
    return _norm(toks[n][0]) in CONJ or _norm(toks[n][0]) in PREP


def mk(text: str, limit: int = 5, max_n: int = 5) -> list[str]:
    """Ключевые фразы — только цельные куски текста, которые читаются отдельно.

    Берутся:
      - целое предложение (если влезает в PHRASE_MAX знаков);
      - первая часть предложения — до первой запятой;
      - её начало, если часть длинная, но обрезка — только на безопасном месте:
        перед союзом или предлогом, а не посреди словосочетания
        («до 6» | «часов», «высотой 2» | «см», «для сбора» | «сока» — нельзя).
    Хвосты после запятой («которая сохраняет тепло…», «предотвращающему
    прилипание», «изготовленных из стали») не берутся: без начала предложения
    они читаются как обрывки.
    Фразы не перекрываются и не повторяют друг друга по основам слов.
    """
    if not text:
        return []

    cands: dict[str, tuple[float, int, str, int, int, int]] = {}
    # norm → (score, n, phrase, № предложения, начало, конец)

    for si, (seg, off) in enumerate(_sentences(text)):
        toks = _tokens(seg)
        if len(toks) < 2:
            continue

        # конец первой части — первая запятая / точка с запятой в предложении
        first_end = len(toks)
        for k in range(len(toks) - 1):
            gap = seg[toks[k][2]: toks[k + 1][1]]
            if any(c in gap for c in ",;:"):
                first_end = k + 1
                break

        # 1) целое предложение
        sentence = text[off + toks[0][1]: off + toks[-1][2]]
        if 10 <= len(sentence) <= PHRASE_MAX:
            words = [t[0] for t in toks]
            if (_ok_phrase(words) and len(_content_stems(words)) >= 2
                    and not _norm(words[-1]).endswith(OBLIQUE_END)):
                key = _norm(sentence)
                score = len(words) * 5 + min(len(sentence), 45) * 0.9 + 4
                if _norm(words[0]) in PREP:
                    score -= 3
                if key not in cands or score > cands[key][0]:
                    cands[key] = (score, len(words), sentence, si, 0, len(toks))

        # 2) первая часть (до запятой) и её начала — только на безопасном срезе
        for n in range(2, first_end + 1):
            words = [toks[k][0] for k in range(n)]
            if not _ok_phrase(words):
                continue
            if len(_content_stems(words)) < 2:
                continue
            if _norm(words[-1]).endswith(OBLIQUE_END):
                continue
            if words[0][:1].isdigit() and n > 2:
                continue
            # обрывок не кончаем на числе: «до 6» | «часов», «высотой 2» | «см»
            if words[-1][:1].isdigit():
                continue
            if not _cut_ok(toks, n, first_end):
                continue
            phrase = text[off + toks[0][1]: off + toks[n - 1][2]]
            if not (10 <= len(phrase) <= PHRASE_MAX):
                continue
            key = _norm(phrase)
            score = n * 5 + min(len(phrase), 45) * 0.9
            if _norm(words[0]) in PREP:
                score -= 3
            if key not in cands or score > cands[key][0]:
                cands[key] = (score, n, phrase, si, 0, n)

    ranked = sorted(cands.values(), key=lambda x: -x[0])

    # основы слов из названия товара (первое предложение) не считаем повтором:
    # «Керамическая кружка» и «Белая кружка из керамики» — разные фразы
    first_seg = next(_sentences(text))[0] if text else ""
    name_stems = _content_stems(_tokens(first_seg) and
                                [t[0] for t in _tokens(first_seg)] or [])

    chosen: list[tuple[float, str]] = []
    chosen_spans: dict[int, list[tuple[int, int]]] = {}
    blocked_spans: dict[int, list[tuple[int, int]]] = {}
    used_stems: set[str] = set()
    for score, n, phrase, si, a, b in ranked:
        spans = chosen_spans.setdefault(si, [])
        if any(a < cb and ca < b for ca, cb in spans):
            continue
        # обрывок уже отброшенной фразы не берём: «Держит тепло» из «Держит тепло до 6 часов»
        if any(a >= ca and b <= cb for ca, cb in blocked_spans.setdefault(si, [])):
            continue
        stems = _content_stems(phrase.split()) - name_stems
        if stems and len(stems & used_stems) / len(stems) > 0.5:
            blocked_spans[si].append((a, b))
            continue
        spans.append((a, b))
        used_stems |= stems
        chosen.append((score, phrase))
        if len(chosen) >= limit:
            break

    # фразы с предлогом в начале читаются как обрывок — ставим их в конец
    chosen.sort(key=lambda x: (_norm(x[1].split()[0]) in PREP, -x[0]))
    return [phrase for _, phrase in chosen]


def verbatim(phrase: str, text: str) -> bool:
    """Фраза встречается в тексте дословно (без учёта регистра)."""
    return phrase.lower().replace("ё", "е") in text.lower().replace("ё", "е")


def keys_report(keys: list[str], text: str) -> list[dict]:
    return [{"key": k, "verbatim": verbatim(k, text)} for k in keys]


def texts_match(text: str, keys: list[str]) -> bool:
    return all(verbatim(k, text) for k in keys)
