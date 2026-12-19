"""Тест повтора при ответе не в JSON. Сеть не используется.

Запуск:  python tests/generator_test.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.generator import ask_model  # noqa: E402

CARD = {"Название": ["Половник"], "материал": ["нержавеющая сталь"]}


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, temperature=0.4, max_tokens=1200):
        self.calls.append((list(messages), temperature))
        return self.replies.pop(0)


GOOD = '{"title": "Половник", "description": "Половник из нержавеющей стали.", ' \
       '"bullets": ["Материал: нержавеющая сталь"]}'

# 1. Сразу JSON — один вызов
c = FakeClient([GOOD])
ans = ask_model(c, CARD, min_desc=10, min_bullets=1)
print("1. сразу JSON:", ans["title"], "| вызовов:", len(c.calls))
assert ans["title"] == "Половник"
assert len(c.calls) == 1

# 2. Первый ответ — текст, второй — JSON
c = FakeClient(["Извините, я не могу описать этот товар.", GOOD])
ans = ask_model(c, CARD, min_desc=10, min_bullets=1)
print("2. текст → повтор:", ans["title"], "| вызовов:", len(c.calls))
assert ans["title"] == "Половник"
assert len(c.calls) == 2
# на второй попытке температура снижена
assert c.calls[1][1] <= 0.2
# в истории есть и ответ модели, и требование переделать
last_msgs = c.calls[1][0]
assert any(m["role"] == "assistant" for m in last_msgs)
assert "ТОЛЬКО JSON" in last_msgs[-1]["content"]

# 3. Модель упорно не даёт JSON — ошибка после всех попыток
c = FakeClient(["нет", "нет", "нет"])
try:
    ask_model(c, CARD, attempts=3, min_desc=10, min_bullets=1)
    raise AssertionError("должно было упасть")
except ValueError as e:
    print("3. три провала → ошибка:", str(e)[:60])
    assert len(c.calls) == 3

# 4. JSON в markdown-обёртке тоже проходит
c = FakeClient(["```json\n" + GOOD + "\n```"])
assert ask_model(c, CARD, min_desc=10, min_bullets=1)["title"] == "Половник"
print("4. markdown-обёртка снята")

# 5. Описание короче min_desc — переспрашиваем
LONG = '{"title": "Половник", "description": "' + ("Половник из нержавеющей стали. " * 5) + '", "bullets": ["Материал: нержавеющая сталь"]}'
c = FakeClient([GOOD, LONG])
ans = ask_model(c, CARD, min_desc=120, max_desc=400, min_bullets=1)
print("5. короткое описание → повтор:", len(ans["description"]), "| вызовов:", len(c.calls))
assert len(c.calls) == 2
assert len(ans["description"]) >= 120
assert "Поправь ответ" in c.calls[1][0][-1]["content"]

print("\n[ OK ] тест повтора JSON пройден")
