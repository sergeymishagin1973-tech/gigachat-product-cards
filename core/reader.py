"""Чтение входной таблицы: CSV или XLSX.

Чинит типичную беду: файл открыли в Excel с русской локалью, сохранили —
и все колонки слиплись в одну (в ячейке строка «sku,товар,...» через запятую).
Признак: одна колонка, а её имя содержит запятые. Тогда перечитываем заново.
"""

from __future__ import annotations

import io

import pandas as pd


def read_table(file) -> pd.DataFrame:
    name = getattr(file, "name", "file.csv").lower()
    if name.endswith((".xlsx", ".xls")):
        df = pd.read_excel(file)
    else:
        raw = file.getvalue() if hasattr(file, "getvalue") else file.read()
        text = None
        for enc in ("utf-8-sig", "utf-8", "cp1251"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise ValueError("Не удалось прочитать CSV: проверь кодировку")
        sep = ";" if text.count(";") > text.count(",") else ","
        df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str)

    df = df.fillna("").astype(str)

    # Файл открывали в Excel с русской локалью → все колонки слиплись в одну.
    if df.shape[1] == 1 and "," in str(df.columns[0]):
        merged = "\n".join([str(df.columns[0])] + df.iloc[:, 0].astype(str).tolist())
        df = pd.read_csv(io.StringIO(merged), sep=",", dtype=str).fillna("").astype(str)

    # выкинуть пустые колонки (бывают от лишних табов при экспорте)
    df = df.loc[:, ~(df == "").all()].copy()
    return df
