"""Тест чтения таблиц: обычный CSV и «слипшийся» xlsx в одну колонку.

Запуск:  python tests/reader_test.py
"""

import io
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.reader import read_table  # noqa: E402


class NamedBytesIO(io.BytesIO):
    """Байтовый поток с именем — как UploadedFile у Streamlit."""
    def __init__(self, data: bytes, name: str):
        super().__init__(data)
        self.name = name


# 1. Обычный CSV
raw = (ROOT / "data" / "demo_input.csv").read_bytes()
df = read_table(NamedBytesIO(raw, "demo_input.csv"))
print("обычный CSV:", df.shape, list(df.columns)[:3])
assert df.shape == (6, 9), df.shape
assert list(df.columns)[0] == "sku"

# 2. «Слипшийся» xlsx: одна колонка, в каждой ячейке — вся строка через запятую.
csv_text = raw.decode("utf-8")
lines = csv_text.splitlines()
header = lines[0]
rows = lines[1:]

slip = pd.DataFrame({header: rows})
xbuf = io.BytesIO()
with pd.ExcelWriter(xbuf, engine="openpyxl") as xw:
    slip.to_excel(xw, index=False, header=True)

df2 = read_table(NamedBytesIO(xbuf.getvalue(), "slip.xlsx"))
print("слипшийся xlsx:", df2.shape, list(df2.columns)[:3])
assert df2.shape == (6, 9), df2.shape
assert list(df2.columns)[0] == "sku"
assert df2.iloc[0]["товар"] == "Термокружка 0.5 л", df2.iloc[0]["товар"]

print("\n[ OK ] тест чтения таблиц пройден")
