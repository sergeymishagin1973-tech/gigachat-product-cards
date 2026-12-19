"""Смоук-тест ядра: без сети, без Streamlit, без ключа GigaChat.

Запуск:  python tests/smoke_test.py
Проверяет: факт-карточку, промпт, разбор JSON, ключевые фразы, четыре барьера.
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import checks, facts, keywords, prompt  # noqa: E402

df = pd.read_csv(ROOT / "data" / "demo_input.csv", dtype=str).fillna("")
cols = list(df.columns)
name_col = facts.detect_name_column(cols)
fact_cols = facts.detect_fact_columns(cols, name_col)

print("колонка-название:", name_col)
print("колонки-факты:  ", fact_cols)

# ── факт-карточка ────────────────────────────────────────────────────────────
card = facts.build_fact_card(df.iloc[0], name_col, fact_cols)
print("\nКАРТОЧКА 1:")
print(facts.card_to_text(card))
assert card["Название"] == ["Термокружка 0.5 л"]
assert "особенности" in card and len(card["особенности"]) == 4

# пустая карточка — только название
card_empty = {"Название": ["Половник"]}
assert facts.card_is_empty(card_empty)

# ── промпт ───────────────────────────────────────────────────────────────────
p = prompt.build_prompt(card)
assert "Используй ВСЕ факты" in p
assert '"title"' in p and "{facts}" not in p
print("\nдлина промпта:", len(p))

# ── разбор ответа ────────────────────────────────────────────────────────────
raw = ('```json\n{"title": "Термокружка 0.5 л Бренд A", '
       '"description": "Термокружка с двойными стенками и вакуумной крышкой. '
       'Корпус из нержавеющей стали, покрытие Soft-Touch.", '
       '"bullets": ["Двойные стенки", "Вакуумная крышка", "Держит температуру до 6 часов"]}\n```')
ans = prompt.normalize_answer(prompt.parse_json(raw))
print("\nРАЗОБРАНО:", ans["title"], "|", len(ans["description"]), "знаков |", len(ans["bullets"]), "буллетов")
assert ans["title"].startswith("Термокружка")
assert len(ans["bullets"]) == 3

# битый JSON: висячая запятая
bad = '{"title": "X", "description": "Y", "bullets": ["a",],}'
assert prompt.parse_json(bad)["title"] == "X"

# ── ключевые фразы ───────────────────────────────────────────────────────────
text = ans["title"] + ". " + ans["description"] + ". " + ". ".join(ans["bullets"]) + "."
keys = keywords.mk(text, limit=5)
print("\nКЛЮЧИ:")
for k in keys:
    print("  •", k, "| дословно:", keywords.verbatim(k, text))
assert keys, "движок не нашёл ни одной фразы"
assert all(keywords.verbatim(k, text) for k in keys), "ключ не найден в тексте"

# ── четыре барьера ───────────────────────────────────────────────────────────
fact_text = facts.card_to_text(card)
rep = checks.run_all(text, fact_text, keys)
print("\nБАРЬЕРЫ на чистом тексте:", {k: v for k, v in rep.items() if v} or "чисто")
assert not rep["numbers"], rep["numbers"]
assert not rep["blacklist"], rep["blacklist"]

dirty = ("Термокружка премиального качества, держит тепло 12 часов. "
         "Категория: термокружки. Удобная ручка.")
rep2 = checks.run_all(dirty, fact_text, ["термокружка со стаканом"])
print("БАРЬЕРЫ на грязном тексте:")
for k, v in rep2.items():
    print(f"  {k}: {v}")
assert rep2["blacklist"], "чёрный список не сработал"
assert rep2["numbers"], "проверка чисел не сработала"
assert "категория" in " ".join(rep2["blacklist"])
assert rep2["keys_missing"], "проверка дословности не сработала"
assert any(x in rep2["evals"] for x in ("премиального", "Удобная")), rep2["evals"]

# число из фактов проходит, выдуманное — нет
t_ok = "Держит температуру до 6 часов, объём 0.5 л."
assert checks.number_violations(t_ok, fact_text) == []
t_bad = "Держит температуру до 12 часов."
assert checks.number_violations(t_bad, fact_text) == ["12"]

print("\n[ OK ] смоук-тест ядра пройден")
