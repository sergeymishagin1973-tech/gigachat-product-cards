"""Тест интерфейса без браузера и без сети: AppTest + демо-режим.

Запуск:  python tests/app_test.py
Проверяет, что Streamlit-скрипт проходит сценарий:
  загрузка демо-таблицы → генерация в демо-режиме → результат в session_state.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
at.run()
assert not at.exception, at.exception

# включаем демо-режим (без GigaChat)
at.checkbox[0].check().run()
assert not at.exception, at.exception

# грузим демо-таблицу
btn = [b for b in at.button if b.label == "Демо-таблица"][0]
btn.click().run()
assert not at.exception, at.exception

# генерируем
gen = [b for b in at.button if "Сгенерировать" in b.label][0]
gen.click().run()
assert not at.exception, at.exception

res = at.session_state["results"]
assert len(res) == 6, f"ожидалось 6 карточек, вышло {len(res)}"

verdicts = [r["verdict"] for r in res]
print("вердикты:", verdicts)
assert "OK" in verdicts, "на полной карточке должен быть OK"
assert verdicts.count("WARN") >= 3, "скудные строки должны давать WARN"

for r in res:
    assert r["title"], "пустой заголовок"
    assert r["description"], "пустое описание"
    assert r["keys"], "нет ключей"
    assert all(k.lower() in (r["title"] + " " + r["description"] + " " + " ".join(r["bullets"])).lower()
               for k in r["keys"]), "ключ не найден в тексте"

print("метрики:", [(m.label, m.value) for m in at.metric])
print("[ OK ] тест интерфейса пройден")
