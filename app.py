"""ИИ-агент: автоматические описания товаров.

Стек: Streamlit (интерфейс) + GigaChat API (генерация) + GitHub (хранение кода).
Ядро — тот же проверенный конвейер, что и в кейсе K08:
факт-карточка → промпт-запрет → JSON → ключевые фразы из текста → 4 барьера.
"""

from __future__ import annotations

import io
import json
import os
import time

import pandas as pd
import streamlit as st

from core import checks, facts, keywords, prompt
from core.gigachat_client import FALLBACK_MODELS, GigaChatClient, GigaChatError
from core.generator import ask_model
from core.reader import read_table

st.set_page_config(
    page_title="ИИ-агент: описания товаров",
    page_icon="🧾",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─────────────────────────────────────────────────────────────────────────────
# Настройки и секреты
# ─────────────────────────────────────────────────────────────────────────────


def secret(name: str, default: str = "") -> str:
    try:
        v = st.secrets.get(name)
        if v:
            return str(v)
    except Exception:
        pass
    return os.environ.get(name, default)


CREDENTIALS = secret("GIGACHAT_CREDENTIALS")
SCOPE = secret("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")

DEFAULTS = {
    "results": [],          # список готовых карточек
    "df": None,             # исходная таблица
    "name_col": None,
    "fact_cols": [],
    "models": None,
}

for k, v in DEFAULTS.items():
    st.session_state.setdefault(k, v)


def make_client(model: str) -> GigaChatClient:
    return GigaChatClient(credentials=CREDENTIALS, scope=SCOPE, model=model)


# ─────────────────────────────────────────────────────────────────────────────
# Шапка
# ─────────────────────────────────────────────────────────────────────────────

st.title("🧾 ИИ-агент: описания товаров")
st.caption(
    "Таблица с характеристиками → готовые карточки: заголовок, описание, "
    "буллеты, ключевые фразы. Каждое слово опирается на факты товара."
)

with st.sidebar:
    st.header("⚙️ Настройки")

    if CREDENTIALS:
        st.success("GigaChat: ключ найден")
    else:
        st.error("GigaChat: ключ не найден")
        st.caption("Добавь секрет `GIGACHAT_CREDENTIALS` в настройках приложения.")

    models = st.session_state["models"] or FALLBACK_MODELS
    if CREDENTIALS and st.session_state["models"] is None:
        with st.spinner("Смотрю доступные модели…"):
            try:
                models = make_client("GigaChat").models()
                st.session_state["models"] = models
            except Exception:
                models = FALLBACK_MODELS

    model = st.selectbox("Модель", models, index=0)

    temperature = st.slider("Температура", 0.0, 1.0, 0.4, 0.05,
                            help="Меньше — строже и ближе к фактам")

    st.subheader("Лимиты")
    c1, c2 = st.columns(2)
    with c1:
        min_desc = st.number_input("Описание от", 40, 400, 120, 10)
        max_title = st.number_input("Заголовок до", 20, 120, 60, 5)
        min_keys = st.number_input("Ключей минимум", 3, 12, 4, 1,
                               help="Фразы теперь не перекрываются — их обычно 4–7 на карточку")
    with c2:
        max_desc = st.number_input("Описание до", 100, 600, 200, 10)
        min_bullets = st.number_input("Буллетов от", 2, 8, 3, 1)
        max_keys = st.number_input("Ключей максимум", 3, 15, 8, 1)

    pause = st.slider("Пауза между запросами, с", 0.0, 5.0, 1.5, 0.5,
                      help="GigaChat любит лимиты: пауза их обходит")

    with st.expander("Чёрный список"):
        bl_text = st.text_area(
            "Запрещённые фразы (по одной в строке)",
            "\n".join(checks.BLACKLIST_DEFAULT),
            height=160,
        )
    blacklist = [x.strip() for x in bl_text.splitlines() if x.strip()]

    demo_mode = st.checkbox(
        "Демо-режим без модели (шаблон)",
        help="Собрать текст из фактов без запроса к GigaChat — проверить интерфейс",
    )

# ─────────────────────────────────────────────────────────────────────────────
# Загрузка таблицы
# ─────────────────────────────────────────────────────────────────────────────

st.subheader("1. Таблица товаров")

up_col, demo_col = st.columns([3, 1])

with up_col:
    upload = st.file_uploader("CSV или XLSX: одна строка = один товар",
                              type=["csv", "xlsx", "xls"])

with demo_col:
    st.write("")
    st.write("")
    use_demo = st.button("Демо-таблица", use_container_width=True)


if use_demo:
    demo_df = pd.read_csv("data/demo_input.csv", dtype=str).fillna("")
    st.session_state["df"] = demo_df
    st.session_state["results"] = []
    st.session_state["upload_sig"] = None
elif upload is not None:
    # Streamlit держит загруженный файл в памяти на каждом перезапуске страницы.
    # Поэтому таблицу и результат сбрасываем ТОЛЬКО когда файл новый,
    # иначе выбор товара в «Карточках» обнулял бы все готовые карточки.
    sig = getattr(upload, "file_id", None) or (upload.name, upload.size)
    if st.session_state.get("upload_sig") != sig:
        try:
            st.session_state["df"] = read_table(upload).fillna("").astype(str)
            st.session_state["results"] = []
            st.session_state["upload_sig"] = sig
        except Exception as e:
            st.error(f"Ошибка чтения файла: {e}")

df: pd.DataFrame | None = st.session_state["df"]

if df is not None and len(df.columns):
    st.dataframe(df.head(20), use_container_width=True)
    st.caption(f"Всего строк: {len(df)} · столбцов: {len(df.columns)}")

    if len(df) > 100:
        st.warning(f"Строк много ({len(df)}). Прогон будет долгим: "
                   f"примерно {len(df) * (1.5 + pause) / 60:.1f} минут.")

    cols = list(df.columns)
    guess_name = facts.detect_name_column(cols)

    c1, c2 = st.columns(2)
    with c1:
        name_col = st.selectbox(
            "Колонка с названием товара",
            cols,
            index=cols.index(guess_name) if guess_name in cols else 0,
        )
    with c2:
        guess_facts = facts.detect_fact_columns(cols, name_col)
        fact_cols = st.multiselect(
            "Колонки-факты (пойдут в карточку)",
            [c for c in cols if c != name_col],
            default=guess_facts,
        )
        if not fact_cols:
            looks_like_result = any(c.lower().strip() in ("seo_title", "seo_description",
                                                          "seo_keywords", "вердикт", "bullets")
                                    for c in cols)
            if looks_like_result:
                st.error("Это таблица-результат (в ней уже готовые тексты: seo_title, "
                         "seo_description, вердикт…). Для генерации нужна ВХОДНАЯ таблица "
                         "с характеристиками: товар, бренд, материал, цвет, размер, особенности.")
            else:
                st.warning("Колонки-факты не выбраны — все строки получат вердикт SKIP. "
                           "Выбери колонки с характеристиками товара.")

    # прочее — колонки, которые не участвуют
    other = [c for c in cols if c not in [name_col] + fact_cols]
    if other:
        st.caption("Не участвуют: " + ", ".join(other))

    st.session_state["name_col"] = name_col
    st.session_state["fact_cols"] = fact_cols

    with st.expander("Что увидит модель (первый товар)"):
        card0 = facts.build_fact_card(df.iloc[0], name_col, fact_cols)
        st.code(prompt.build_prompt(card0, int(min_desc), int(max_desc),
                                    int(max_title), int(min_bullets), 5))

# ─────────────────────────────────────────────────────────────────────────────
# Генерация
# ─────────────────────────────────────────────────────────────────────────────

st.subheader("2. Генерация")


def make_demo_answer(card: dict[str, list[str]]) -> dict:
    """Шаблон офлайн: без модели. Только для проверки интерфейса."""
    name = (card.get("Название") or ["Товар"])[0]
    parts = []
    bullets = []
    for k, v in card.items():
        if k == "Название":
            continue
        joined = "; ".join(v)
        parts.append(f"{k}: {joined}")
        bullets.append(f"{k}: {joined}")
    desc = f"{name}. " + ". ".join(parts) + "."
    return {"title": name, "description": desc, "bullets": bullets[:5]}


def build_card_row(row: pd.Series, card: dict[str, list[str]], answer: dict,
                   fact_text: str) -> dict:
    text_all = " ".join([answer["title"] + ".", answer["description"] + "."] +
                        [b + "." for b in answer["bullets"]])
    keys = keywords.mk(text_all, limit=int(max_keys))
    report = checks.run_all(text_all, fact_text, keys, blacklist)

    problems = []
    if len(answer["description"]) < min_desc:
        problems.append(f"описание {len(answer['description'])} < {int(min_desc)}")
    if len(answer["description"]) > max_desc:
        problems.append(f"описание {len(answer['description'])} > {int(max_desc)}")
    if len(answer["title"]) > max_title:
        problems.append(f"заголовок {len(answer['title'])} > {int(max_title)}")
    if len(keys) < min_keys:
        problems.append(f"ключей {len(keys)} < {int(min_keys)}")
    if report["blacklist"]:
        problems.append("ЧС: " + ", ".join(report["blacklist"]))
    if report["evals"]:
        problems.append("оценки: " + ", ".join(report["evals"]))
    if report["numbers"]:
        problems.append("числа: " + ", ".join(report["numbers"]))
    if report["keys_missing"]:
        problems.append("ключ не в тексте: " + ", ".join(report["keys_missing"]))

    if report["blacklist"] or report["numbers"]:
        verdict = "FAIL"
    elif problems:
        verdict = "WARN"
    else:
        verdict = "OK"

    return {
        "sku": str(row.get("sku") or row.get("SKU") or row.get("артикул") or ""),
        "товар": (card.get("Название") or [""])[0],
        "title": answer["title"],
        "description": answer["description"],
        "bullets": answer["bullets"],
        "keys": keys,
        "len_title": len(answer["title"]),
        "len_desc": len(answer["description"]),
        "n_keys": len(keys),
        "verdict": verdict,
        "problems": "; ".join(problems),
        "error": "",
    }


def generate_all():
    if df is None or not len(df):
        st.warning("Сначала загрузи таблицу")
        return

    rows = df.to_dict("records")
    out = []
    progress = st.progress(0.0)
    status = st.empty()
    client = None if demo_mode else (make_client(model) if CREDENTIALS else None)

    if not demo_mode and client is None:
        st.error("Нет ключа GigaChat. Добавь секрет GIGACHAT_CREDENTIALS или включи демо-режим.")
        return

    for i, rec in enumerate(rows):
        row = pd.Series(rec)
        status.write(f"Обрабатываю {i + 1}/{len(rows)}: {rec.get(name_col, '')}")

        card = facts.build_fact_card(row, name_col, fact_cols)
        fact_text = facts.card_to_text(card)

        if facts.card_is_empty(card):
            out.append({
                "sku": str(rec.get("sku", "")), "товар": (card.get("Название") or [""])[0],
                "title": "", "description": "", "bullets": [], "keys": [],
                "len_title": 0, "len_desc": 0, "n_keys": 0,
                "verdict": "SKIP", "problems": "нет фактов — нечего писать", "error": "",
            })
            progress.progress((i + 1) / len(rows))
            continue

        try:
            used_template = False
            if demo_mode:
                answer = prompt.normalize_answer(make_demo_answer(card))
            else:
                try:
                    answer = ask_model(
                        client, card,
                        temperature=temperature,
                        min_desc=int(min_desc), max_desc=int(max_desc),
                        max_title=int(max_title),
                        min_bullets=int(min_bullets), max_bullets=5,
                    )
                except ValueError as e:
                    # модель так и не дала JSON — строку не теряем:
                    # собираем карточку из фактов по шаблону и помечаем это
                    answer = prompt.normalize_answer(make_demo_answer(card))
                    used_template = True
                    why = str(e)[:160]

            res = build_card_row(row, card, answer, fact_text)
            if used_template:
                res["problems"] = (f"модель не вернула JSON — собрано по шаблону ({why}); "
                                   + res["problems"]).strip("; ")
                res["verdict"] = "WARN" if res["verdict"] == "OK" else res["verdict"]
            out.append(res)

        except GigaChatError as e:
            out.append({
                "sku": str(rec.get("sku", "")), "товар": (card.get("Название") or [""])[0],
                "title": "", "description": "", "bullets": [], "keys": [],
                "len_title": 0, "len_desc": 0, "n_keys": 0,
                "verdict": "ERROR", "problems": "", "error": str(e)[:300],
            })
        except Exception as e:  # noqa: BLE001
            out.append({
                "sku": str(rec.get("sku", "")), "товар": (card.get("Название") or [""])[0],
                "title": "", "description": "", "bullets": [], "keys": [],
                "len_title": 0, "len_desc": 0, "n_keys": 0,
                "verdict": "ERROR", "problems": "", "error": f"{type(e).__name__}: {e}"[:300],
            })

        progress.progress((i + 1) / len(rows))
        time.sleep(pause)

    status.empty()
    progress.empty()
    st.session_state["results"] = out


if df is not None and len(df):
    go = st.button("▶️ Сгенерировать карточки", type="primary", use_container_width=True)
    if go:
        generate_all()
        st.success("Готово")

# ─────────────────────────────────────────────────────────────────────────────
# Результат
# ─────────────────────────────────────────────────────────────────────────────

res: list[dict] = st.session_state["results"]

if res:
    st.subheader("3. Результат")

    done = [r for r in res if r["verdict"] not in ("ERROR", "SKIP")]
    errs = [r for r in res if r["verdict"] == "ERROR"]

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Собрано", f"{len(done)} из {len(res)}")
    m2.metric("Медиана описания", int(pd.Series([r["len_desc"] for r in done]).median()) if done else 0)
    m3.metric("В норме", sum(1 for r in done if r["verdict"] == "OK"))
    m4.metric("Ошибок API", len(errs))

    if errs:
        st.warning(f"Не собрались: {', '.join(r['sku'] or r['товар'] for r in errs)}. "
                   "Нажми генерацию ещё раз — уже готовые перезапишутся.")
        st.caption("Что ответил сервис: " + " | ".join(
            f"{r['sku'] or r['товар']}: {r['error'][:160]}" for r in errs))

    tabs = st.tabs(["Карточки", "Таблица", "Скачать"])

    with tabs[0]:
        labels = [f"{r['sku']} — {r['товар']}" for r in done]
        if labels:
            pick = st.selectbox("Товар", range(len(labels)),
                                format_func=lambda i: labels[i])
            r = done[pick]
            st.markdown(f"### {r['title']}")
            st.write(r["description"])
            st.markdown("\n".join(f"- {b}" for b in r["bullets"]))
            st.caption("Ключевые фразы: " + " · ".join(r["keys"]))
            if r["problems"]:
                st.warning(r["problems"])
            else:
                st.success("Проверки пройдены")
        else:
            st.info("Готовых карточек нет")

    with tabs[1]:
        table = pd.DataFrame([{
            "sku": r["sku"], "товар": r["товар"], "заголовок": r["title"],
            "описание": r["description"], "буллеты": " | ".join(r["bullets"]),
            "ключи": ", ".join(r["keys"]), "длина": r["len_desc"],
            "вердикт": r["verdict"], "проблемы": r["problems"], "ошибка": r["error"],
        } for r in res])
        st.dataframe(table, use_container_width=True)

    with tabs[2]:
        out_table = pd.DataFrame([{
            "sku": r["sku"], "товар": r["товар"],
            "seo_title": r["title"], "seo_description": r["description"],
            "seo_keywords": ", ".join(r["keys"]), "bullets": " | ".join(r["bullets"]),
            "длина_описания": r["len_desc"], "ключей": r["n_keys"],
            "вердикт": r["verdict"], "проблемы": r["problems"],
        } for r in res])
        st.download_button(
            "⬇️ Скачать CSV",
            out_table.to_csv(index=False).encode("utf-8-sig"),
            file_name="seo_cards.csv", mime="text/csv",
        )
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            out_table.to_excel(xw, index=False, sheet_name="Карточки")
        st.download_button(
            "⬇️ Скачать XLSX", buf.getvalue(),
            file_name="seo_cards.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
