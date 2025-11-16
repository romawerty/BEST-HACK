"""
metrics_and_tests.py

Скрипт для:
- прогонки тестовых адресов через геокодер;
- расчёта метрик качества по тестовому набору.

Использует:
  - ImprovedGeocoder / BaselineGeocoder из geocoder_classic_osm.py
  - функции address_text_score, coord_score, combined_score
"""

import argparse
import math
import statistics as stats
from typing import List, Dict, Any, Optional

import pandas as pd

from geocoder_classic_osm import (
    load_addresses_from_db,
    BaselineGeocoder,
    ImprovedGeocoder,
    address_text_score,
    coord_score,
    combined_score,
)


# -----------------------------
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# -----------------------------

def compose_address_from_obj(obj: Dict[str, Any]) -> str:
    """
    Собираем строку адреса из объекта, возвращённого геокодером.
    Формат: "г. Москва, улица Крутицкий Вал, 26 с2".
    """
    parts = []
    if obj.get("locality"):
        parts.append(str(obj["locality"]))
    if obj.get("street"):
        parts.append(str(obj["street"]))
    if obj.get("number"):
        parts.append(str(obj["number"]))
    return ", ".join(parts)


def evaluate_one(
    geocoder,
    query: str,
    true_address: Optional[str] = None,
    true_lat: Optional[float] = None,
    true_lon: Optional[float] = None,
    top_k: int = 1,
) -> Dict[str, Any]:
    """
    Запускает геокодер для одного запроса и считает метрики
    по лучшему кандидату (objects[0]), если есть эталон.

    Возвращает словарь:
      {
        "query": ...,
        "pred_address": ... или None,
        "true_address": ... или None,
        "text_score": float or None,
        "geo_score": float or None,
        "combined_score": float or None,
        "dist_m": float or None,
        "has_prediction": bool
      }
    """
    result = geocoder.geocode(query, top_k=top_k)
    objects = result.get("objects", []) or []

    if not objects:
        return {
            "query": query,
            "pred_address": None,
            "true_address": true_address,
            "text_score": 0.0 if true_address else None,
            "geo_score": 0.0 if (true_lat is not None and true_lon is not None) else None,
            "combined_score": 0.0
            if (true_address and true_lat is not None and true_lon is not None)
            else None,
            "dist_m": None,
            "has_prediction": False,
        }

    best = objects[0]
    pred_address = compose_address_from_obj(best)
    pred_lat = float(best["lat"])
    pred_lon = float(best["lon"])

    text_score = None
    geo_score = None
    comb_score = None
    dist_m = None

    # Текстовая метрика
    if true_address:
        text_score = address_text_score(pred_address, true_address)

    # Гео-метрика
    if true_lat is not None and true_lon is not None:
        geo_score = coord_score(pred_lat, pred_lon, true_lat, true_lon, d_max=500.0)
        # coord_score внутри использует haversine, но нам ещё полезно вернуть само расстояние
        # Для этого считаем из combined_score с alpha=0, но проще — вручную:
        # Можем посчитать расстояние через обратную формулу:
        # score = 1 - d/d_max -> d = (1 - score)*d_max
        if geo_score is not None:
            dist_m = (1.0 - geo_score) * 500.0

    # Комбинированная метрика (если есть всё сразу)
    if (true_address is not None) and (true_lat is not None and true_lon is not None):
        comb_score = combined_score(
            pred_address,
            true_address,
            pred_lat,
            pred_lon,
            true_lat,
            true_lon,
            alpha=0.5,
            d_max=500.0,
        )

    return {
        "query": query,
        "pred_address": pred_address,
        "true_address": true_address,
        "text_score": text_score,
        "geo_score": geo_score,
        "combined_score": comb_score,
        "dist_m": dist_m,
        "has_prediction": True,
    }


# -----------------------------
# ВСТРОЕННЫЕ ТЕСТОВЫЕ ЗАПРОСЫ
# -----------------------------

BUILTIN_TEST_QUERIES = [
    "Ботаническая 12",
    "Москва, Ботаническая улица, 12",
    "ул Автозаводская 6",
    "Москва, улица Крутицкий Вал, 26 с2",
    "Крутицкий Вал 26 с2",
    "26 с2, Москва, улица Крутицкий Вал",
    "Проспект Андропова 6",
    "Ботаическая 11",  # опечатка
    "Стремянный переулок 36",  # сложный кейс
]


def run_builtin_tests(geocoder) -> None:
    """Прогоняет встроенный набор тестовых адресов и печатает ответы."""
    print("\n=== Встроенные тестовые запросы ===\n")
    for q in BUILTIN_TEST_QUERIES:
        print(f"Адрес: {q}")
        result = geocoder.geocode(q, top_k=5)
        print("Результат:")
        print(result)
        print("-" * 60)


# -----------------------------
# ОЦЕНКА НА CSV-ТЕСТЕ
# -----------------------------

def evaluate_on_csv(
    geocoder,
    test_path: str,
    top_k: int = 1,
) -> None:
    """
    Ожидает CSV с колонками:
      - query        — строка запроса
      - true_address — эталонный адрес (в человекочитаемом виде)
      - true_lat     — эталонная широта
      - true_lon     — эталонная долгота

    Для каждой строки берётся лучший кандидат (top_k=1),
    считаются метрики и печатается:
      - первые несколько строк с предсказаниями
      - ОДНА таблица с итоговыми агрегированными метриками.
    """
    df_test = pd.read_csv(test_path)
    required_cols = {"query", "true_address", "true_lat", "true_lon"}
    missing = required_cols - set(df_test.columns)
    if missing:
        raise ValueError(
            f"В тестовом файле отсутствуют колонки: {', '.join(sorted(missing))}"
        )

    results: List[Dict[str, Any]] = []
    for _, row in df_test.iterrows():
        query = str(row["query"])
        true_address = str(row["true_address"]) if not pd.isna(row["true_address"]) else None
        true_lat = float(row["true_lat"]) if not pd.isna(row["true_lat"]) else None
        true_lon = float(row["true_lon"]) if not pd.isna(row["true_lon"]) else None

        res = evaluate_one(
            geocoder,
            query=query,
            true_address=true_address,
            true_lat=true_lat,
            true_lon=true_lon,
            top_k=top_k,
        )
        results.append(res)

    df_res = pd.DataFrame(results)

    print("\n=== П первые 5 строк с предсказаниями ===\n")
    print(
        df_res.head(5)[
            [
                "query",
                "pred_address",
                "true_address",
                "text_score",
                "geo_score",
                "combined_score",
                "dist_m",
            ]
        ].to_string(index=False)
    )

    # --- Агрегированные метрики в таблице ---

    def _valid(series: pd.Series):
        return [v for v in series.dropna().tolist() if isinstance(v, (int, float))]

    text_vals = _valid(df_res["text_score"])
    geo_vals = _valid(df_res["geo_score"])
    comb_vals = _valid(df_res["combined_score"])
    dist_vals = _valid(df_res["dist_m"])

    n_total = len(df_res)
    n_pred = int(df_res["has_prediction"].sum())

    summary = {
        "n_queries": [n_total],
        "n_with_prediction": [n_pred],
        "text_mean": [stats.mean(text_vals) if text_vals else None],
        "text_median": [stats.median(text_vals) if text_vals else None],
        "geo_mean": [stats.mean(geo_vals) if geo_vals else None],
        "geo_median": [stats.median(geo_vals) if geo_vals else None],
        "combined_mean": [stats.mean(comb_vals) if comb_vals else None],
        "combined_median": [stats.median(comb_vals) if comb_vals else None],
        "dist_mean_m": [stats.mean(dist_vals) if dist_vals else None],
        "dist_median_m": [stats.median(dist_vals) if dist_vals else None],
        "dist_max_m": [max(dist_vals) if dist_vals else None],
    }

    summary_df = pd.DataFrame(summary)

    print("\n=== Таблица итоговых метрик ===\n")
    print(summary_df.to_string(index=False))


# -----------------------------
# CLI
# -----------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Скрипт для оценки геокодера: встроенные тесты + метрики по CSV.",
    )
    parser.add_argument(
        "--mode", choices=["baseline", "improved"], default="improved",
        help="Режим геокодера (baseline или improved)",
    )
    parser.add_argument(
        "--max-rows", type=int, default=None,
        help="Ограничить число адресов из БД (для отладки)",
    )
    parser.add_argument(
        "--test-file", type=str, default=None,
        help="Путь к CSV с тестовым набором (query,true_address,true_lat,true_lon). "
             "Если не указан — считаем только встроенные тесты.",
    )
    parser.add_argument(
        "--top-k", type=int, default=1,
        help="Сколько кандидатов считать (для метрик берётся лучший, objects[0]).",
    )

    args = parser.parse_args()

    print("Загружаем адреса из БД (re_data)...")
    df = load_addresses_from_db()
    if args.max_rows is not None and not df.empty:
        df = df.head(args.max_rows)

    print(f"Загружено записей: {len(df)}")
    if not df.empty:
        print(df.head(5)[["full_address", "lon", "lat"]].to_string(index=False))

    geocoder = BaselineGeocoder(df) if args.mode == "baseline" else ImprovedGeocoder(df)

    # 1) Встроенные тесты
    run_builtin_tests(geocoder)

    # 2) Если указан CSV — считаем метрики
    if args.test_file:
        evaluate_on_csv(geocoder, args.test_file, top_k=args.top_k)
    else:
        print(
            "\nТестовый CSV не указан (--test-file). "
            "Запущены только встроенные тестовые запросы."
        )


if __name__ == "__main__":
    main()