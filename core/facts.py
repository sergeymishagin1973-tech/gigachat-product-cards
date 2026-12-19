"""Факт-карточка из строки таблицы — под любые колонки, не только посуду.

Смысл этапа: модель должна видеть только выжимку «поле: значение», без
служебных колонок и без шума. Всё, что попало в карточку, считается правдой,
на которую модели разрешено опираться.
"""

from __future__ import annotations

import re

import pandas as pd

NAME_CANDIDATES = ("товар", "название", "наименование", "name", "product",
                   "item", "title", "наименование товара")

# колонки, которые заведомо не являются фактами о товаре
SERVICE_COLUMNS = {"sku", "артикул", "id", "код", "штрихкод", "barcode",
                   "цена", "price", "остаток", "stock", "ссылка", "url",
                   "категория", "category", "ключевые_слова", "keywords",
                   "seo_keywords", "seo_title", "seo_description", "буллеты",
                   "bullets", "длина_описания", "ключей", "норма_тз_150", "вердикт"}


def detect_name_column(columns: list[str]) -> str | None:
    low = {c.lower().strip(): c for c in columns}
    for cand in NAME_CANDIDATES:
        if cand in low:
            return low[cand]
    return None


def detect_fact_columns(columns: list[str], name_col: str | None) -> list[str]:
    out = []
    for c in columns:
        if c == name_col:
            continue
        if c.lower().strip() in SERVICE_COLUMNS:
            continue
        out.append(c)
    return out


def _split_values(raw) -> list[str]:
    """'a; b; c' → ['a','b','c']. Пустые и None выбрасываются."""
    if raw is None:
        return []
    s = str(raw).strip()
    if not s or s.lower() in ("nan", "none", "—", "-"):
        return []
    # в таблицах перечисление обычно через ';' — запятую не трогаем:
    # она может быть частью значения (например, «8,5 см»)
    parts = [p.strip(" .") for p in s.split(";")]
    return [p for p in parts if p and p.lower() not in ("nan", "none")]


def build_fact_card(row: pd.Series, name_col: str | None,
                    fact_cols: list[str]) -> dict[str, list[str]]:
    card: dict[str, list[str]] = {}
    if name_col:
        card["Название"] = _split_values(row.get(name_col))
    for c in fact_cols:
        vals = _split_values(row.get(c))
        if vals:
            card[c] = vals
    return card


def card_to_text(card: dict[str, list[str]]) -> str:
    lines = []
    for k, v in card.items():
        lines.append(f"{k}: {'; '.join(v)}")
    return "\n".join(lines)


def card_is_empty(card: dict[str, list[str]]) -> bool:
    """Карточка пуста, если нет ничего кроме названия."""
    facts = [k for k in card if k != "Название"]
    return not facts


def norm_text(s: str) -> str:
    return (str(s).lower().replace("ё", "е")
            .replace("–", "-").replace("—", "-").replace("«", '"').replace("»", '"'))


def words_of(text: str) -> list[str]:
    return re.findall(r"[A-Za-zА-Яа-яЁё0-9]+(?:-[A-Za-zА-Яа-яЁё0-9]+)*", text)
