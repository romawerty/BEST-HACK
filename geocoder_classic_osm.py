"""
Геокодер по адресам из PostgreSQL (таблица re_data).

Содержит:
- нормализацию и разбор адресов
- Левенштейн и нечеткие метрики
- гео-метрики (ошибка и скор)
- загрузку адресов из БД
- базовый и улучшенный геокодеры
"""

import re
import math
from dataclasses import dataclass, asdict
from typing import List, Optional, Dict, Any
import pandas as pd
import osmium

# Утилиты нормализации
def normalize_text(s: str) -> str:
    if not isinstance(s, str):
        return ""
    return " ".join(s.lower().split())

STREET_TYPE_WORDS = {
    "улица", "ул", "ул.", "улица.", "проспект", "пр-кт", "просп.", "пр-т",
    "переулок", "пер", "пер.", "шоссе", "ш.", "ш", "проезд", "пр-д",
    "площадь", "пл", "пл.", "бульвар", "бул", "бул.", "набережная", "наб", "наб."
}

def normalize_street_for_matching(s: str) -> str:
    if not isinstance(s, str):
        return ""
    s = s.lower()
    tokens = re.split(r"\s+", s)
    tokens = [t for t in tokens if t not in STREET_TYPE_WORDS]
    return " ".join(tokens)

# OSM Handler для извлечения адресов
class AddressHandler(osmium.SimpleHandler):
    def __init__(self, max_rows: Optional[int] = None):
        super().__init__()
        self.rows: List[Dict[str, Any]] = []
        self.max_rows = max_rows

    def _check_limit(self) -> bool:
        return self.max_rows is not None and len(self.rows) >= self.max_rows

    def _city_is_moscow(self, city: str) -> bool:
        if not city:
            return False
        return "моск" in city.lower()

    def _add_object(self, obj, tags, lon: float, lat: float, obj_type: str):
        if self._check_limit():
            return

        street = tags.get("addr:street", "")
        housenumber = tags.get("addr:housenumber", "")
        city = tags.get("addr:city", "")

        if not street or not housenumber:
            return

        if not self._city_is_moscow(city):
            return

        self.rows.append({
            "osm_type": obj_type,
            "osm_id": int(obj.id),
            "locality": "г. Москва",
            "street": street,
            "street_norm": normalize_street_for_matching(street),
            "number": housenumber,
            "lon": float(lon),
            "lat": float(lat),
            "district": tags.get("addr:district", ""),
            "suburb": tags.get("addr:suburb", ""),
            "postcode": tags.get("addr:postcode", ""),
        })

    def node(self, n):
        if self._check_limit():
            return
        if not n.location.valid():
            return
        if "addr:street" in n.tags or "addr:housenumber" in n.tags:
            self._add_object(n, n.tags, n.location.lon, n.location.lat, "node")

    def way(self, w):
        if self._check_limit():
            return

        has_addr = "addr:street" in w.tags or "addr:housenumber" in w.tags
        if not has_addr and "building" not in w.tags:
            return

        xs, ys = [], []
        for nd in w.nodes:
            if nd.location.valid():
                xs.append(nd.location.lon)
                ys.append(nd.location.lat)
        if not xs:
            return

        lon = sum(xs) / len(xs)
        lat = sum(ys) / len(ys)
        self._add_object(w, w.tags, lon, lat, "way")

# Основная функция загрузки данных
def load_addresses_from_pbf(pbf_path: str, max_rows: Optional[int] = None) -> pd.DataFrame:
    handler = AddressHandler(max_rows=max_rows)
    print(f"Читаем PBF: {pbf_path}")
    try:
        handler.apply_file(pbf_path, locations=True)
    except:
        print('Добавьте в папку \"data\" датасет с названием \"open_street_map_data.osm.pbf\"')
    print(f"Извлечено адресных объектов: {len(handler.rows)}")

    if not handler.rows:
        raise RuntimeError("Не найдено ни одного адресного объекта в Москве.")

    df = pd.DataFrame(handler.rows)
    df["full_address"] = df["locality"] + ", " + df["street"] + ", " + df["number"]
    df["full_address_norm"] = df["full_address"].apply(normalize_text)

    # Центры улиц (по нормализованному названию)
    grouped = df.groupby("street_norm")[["lat", "lon"]].transform("mean")
    df["street_center_lat"] = grouped["lat"]
    df["street_center_lon"] = grouped["lon"]

    return df

# Загрузка данных выполняется только при запуске скрипта напрямую, не при импорте
if __name__ == "__main__":
    # Загрузка данных
    df = load_addresses_from_pbf('data/open_street_map_data.osm.pbf')

    # Проверка результата
    print(f"\nЗагружено {len(df)} записей")
    print("\nПервые 5 строк:")
    print(df[['street', 'number', 'lat', 'lon']].head())
    print(f"\nКолонки: {list(df.columns)}")


# ============
# НОРМАЛИЗАЦИЯ ТЕКСТА И АДРЕСОВ
# ============

def normalize_text(s: str) -> str:
    """Простая нормализация: lower + убираем лишние пробелы."""
    if not isinstance(s, str):
        return ""
    return " ".join(s.lower().split())


STREET_TYPE_WORDS = {
    "улица", "ул", "ул.", "улица.",
    "проспект", "пр-кт", "просп.", "пр-т",
    "переулок", "пер", "пер.",
    "шоссе", "ш.", "ш",
    "проезд", "пр-д",
    "площадь", "пл", "пл.",
    "бульвар", "бул", "бул.",
    "набережная", "наб", "наб.",
    "аллея", "тупик", "линия",
}

# токены вида "к2", "с3", "стр4", "корп5" и т.п., которые не должны попадать в название улицы
BUILDING_SUFFIX_TOKEN_RE = re.compile(
    r"^(к|к\.|корпус|корп\.|с|стр\.?|строение)[0-9а-я]*$"
)

# служебные слова, которые мало влияют на смысл адреса
# !!! ДОБАВИЛИ "москва" и все STREET_TYPE_WORDS, чтобы они не штрафовали similarity
ADDRESS_STOP_WORDS = {
    "рф",
    "россия",
    "г", "г.", "город",
    "москва",  # мы работаем только по Москве, можно не учитывать
    "дом", "д", "д.",
    "корпус", "корп.", "корп", "к", "к.",
    "строение", "строен.", "стр", "стр.",
    "квартира", "кв", "кв.",
} | STREET_TYPE_WORDS

PUNCT_RE = re.compile(r"[.,;:]+")


def normalize_street_for_matching(s: str) -> str:
    """
    Нормализация названия улицы для матчинга:
    - нижний регистр
    - выкидываем типы улиц (ул., проспект и т.п.)
    - выкидываем служебные слова (г., город и т.п.)
    - выкидываем токены корпусов/строений ("к2", "с3", "стр4" и т.п.)
    """
    if not isinstance(s, str):
        return ""
    s = s.lower()
    tokens = re.split(r"\s+", s)
    cleaned = []
    for t in tokens:
        if not t:
            continue
        if t in STREET_TYPE_WORDS:
            continue
        if t in ADDRESS_STOP_WORDS:
            continue
        if BUILDING_SUFFIX_TOKEN_RE.match(t):
            continue
        cleaned.append(t)
    return " ".join(cleaned)


def normalize_address_for_similarity(s: str) -> str:
    """
    Нормализация адреса для сравнения "полного адреса" в произвольном порядке.

    Делает:
      - lower
      - заменяет .,;: на пробелы
      - убирает служебные слова (г., город, Москва, дом, улица и т.п.)
      - убирает токены вида "к2", "с3", "стр4"
      - ё -> е
      - сортирует токены, чтобы порядок слов не влиял
    """
    if not isinstance(s, str):
        return ""

    s = s.lower()
    s = s.replace("ё", "е")
    s = PUNCT_RE.sub(" ", s)

    tokens = re.split(r"\s+", s)
    cleaned = []
    for t in tokens:
        if not t:
            continue
        if t in ADDRESS_STOP_WORDS:
            continue
        if BUILDING_SUFFIX_TOKEN_RE.match(t):
            continue
        cleaned.append(t)

    tokens_sorted = sorted(cleaned)
    return " ".join(tokens_sorted)


def parse_query(query: str) -> Dict[str, str]:
    """
    Разбираем строку запроса на:
    - q_norm            — нормализованный полный текст (без пунктуации)
    - street_query_norm — нормализованная строка для сравнения улиц
    - house_query_norm  — номер дома как строка (включая корпус/строение, если есть)
    """
    # 1) Базовая нормализация
    q_norm = normalize_text(query)        # lower + лишние пробелы
    q_norm = q_norm.replace("ё", "е")
    # КРИТИЧНО: убираем запятые/точки/двоеточия, чтобы "москва" стала словом
    q_norm = PUNCT_RE.sub(" ", q_norm)    # PUNCT_RE = re.compile(r"[.,;:]+")

    # 2) Пытаемся найти сложный номер: "26 с2", "26к2", "26 корп 2", "26 стр.3"
    house = ""
    complex_match = re.search(
        r"(\d+)\s*(к|к\.|корпус|корп\.|с|стр\.?|строение)\s*([0-9а-я]+)",
        q_norm,
        flags=re.IGNORECASE,
    )
    if complex_match:
        num = complex_match.group(1)
        kind = complex_match.group(2).lower()
        suf = complex_match.group(3).lower()
        if kind.startswith("к"):
            kind_norm = "к"
        elif kind.startswith("стр") or kind.startswith("стро"):
            kind_norm = "с"
        else:
            kind_norm = kind[0]
        house = f"{num}{kind_norm}{suf}"
        street_part = q_norm.replace(complex_match.group(0), " ")
    else:
        # Fallback: последний номер вида "12", "12к2" и т.п.
        house_match = None
        for m in re.finditer(r"\b(\d+[0-9а-яa-z\-\/]*)\b", q_norm, flags=re.IGNORECASE):
            house_match = m
        if house_match:
            house = house_match.group(1)
            street_part = q_norm.replace(house, " ")
        else:
            street_part = q_norm

    # 3) Убираем "д.", "дом"
    street_part = re.sub(r"\b(д\.?|дом)\b", " ", street_part, flags=re.IGNORECASE)
    # 4) Убираем "город Москва", "г. Москва" и просто "Москва"
    street_part = re.sub(r"\b(город|г\.)\s*москва\b", " ", street_part, flags=re.IGNORECASE)
    street_part = re.sub(r"\bмосква\b", " ", street_part, flags=re.IGNORECASE)

    street_query_norm = normalize_street_for_matching(street_part)

    return {
        "q_norm": q_norm,                         # уже очищенный текст без пунктуации
        "street_query_norm": street_query_norm,   # типа "ботаническая" или "крутицкий вал"
        "house_query_norm": (house or "").lower()
    }

# ============
# ЛЕВЕНШТЕЙН И НЕЧЁТКИЕ МЕТРИКИ
# ============

def levenshtein(a: str, b: str) -> int:
    """Классический алгоритм Левенштейна (динамика)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)

    m, n = len(a), len(b)
    dp = [[0] * (n + 1) for _ in range(m + 1)]

    for i in range(m + 1):
        dp[i][0] = i
    for j in range(n + 1):
        dp[0][j] = j

    for i in range(1, m + 1):
        ca = a[i - 1]
        for j in range(1, n + 1):
            cb = b[j - 1]
            cost = 0 if ca == cb else 1
            dp[i][j] = min(
                dp[i - 1][j] + 1,
                dp[i][j - 1] + 1,
                dp[i - 1][j - 1] + cost,
            )
    return dp[m][n]


def similarity_levenshtein(s1: str, s2: str) -> float:
    """
    Нормированный скор по Левенштейну в [0,1], как в условии:
    score = 1 - L(A_pred, A_true) / max(len(...))
    """
    if not s1 or not s2:
        return 0.0
    dist = levenshtein(s1, s2)
    denom = max(len(s1), len(s2))
    if denom == 0:
        return 0.0
    return 1.0 - dist / denom


def split_house_number(h: str):
    """
    Разбиваем номер дома на:
    - основное число (int), например: '11к2' -> 11
    - суффикс (строка), например: '11к2' -> 'к2'
    """
    if not isinstance(h, str):
        return None, ""
    h = h.strip().lower()
    m = re.match(r"(\d+)(.*)", h)
    if not m:
        return None, h
    main = int(m.group(1))
    suffix = m.group(2).strip()
    return main, suffix


def housenumber_similarity(q_house: str, cand_house: str) -> float:
    """
    Схожесть номеров дома:
    - 1.0 — совпадает и число, и (примерно) суффикс
    - ~0.7-0.9 — совпадает число, суффикс отличается
    - постепенно падает при разнице чисел
    - 0.0 — если совсем разные
    """
    q = (q_house or "").strip().lower()
    c = (cand_house or "").strip().lower()
    if not q or not c:
        return 0.0

    q_main, q_suf = split_house_number(q)
    c_main, c_suf = split_house_number(c)

    # если не получилось выделить числа — fallback
    if q_main is None or c_main is None:
        if q == c:
            return 1.0
        if c.startswith(q) or q.startswith(c):
            return 0.7
        return 0.0

    diff = abs(q_main - c_main)
    if diff == 0:
        base = 1.0
    else:
        base = max(0.0, 1.0 - diff / 5.0)

    if q_suf and c_suf:
        if q_suf == c_suf:
            base = min(1.0, base + 0.1)
        elif c_suf.startswith(q_suf) or q_suf.startswith(c_suf):
            base = min(1.0, base + 0.05)

    return base


# ============
# ГЕО-УТИЛИТЫ И МЕТРИКИ
# ============

EARTH_RADIUS_M = 6371000.0


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
        return float("inf")

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = math.sin(d_phi / 2.0) ** 2 + \
        math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2

    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return EARTH_RADIUS_M * c


def geo_street_center_bonus(
    lat: float,
    lon: float,
    center_lat: float,
    center_lon: float,
    d_max: float = 2000.0,
) -> float:
    """Гео-бонус: чем ближе объект к центру улицы, тем выше бонус."""
    if center_lat is None or center_lon is None:
        return 0.0
    d = haversine_distance_m(lat, lon, center_lat, center_lon)
    if not math.isfinite(d):
        return 0.0
    score = 1.0 - d / d_max
    return max(0.0, min(1.0, score))


def address_text_score(a_pred: str, a_true: str) -> float:
    """Текстовая метрика качества адреса по формуле из условия."""
    a_pred_norm = normalize_text(a_pred)
    a_true_norm = normalize_text(a_true)

    if not a_pred_norm and not a_true_norm:
        return 1.0
    if not a_pred_norm or not a_true_norm:
        return 0.0

    dist = levenshtein(a_pred_norm, a_true_norm)
    denom = max(len(a_pred_norm), len(a_true_norm))
    if denom == 0:
        return 0.0

    score = 1.0 - dist / denom
    return max(0.0, min(1.0, score))


def coord_error_m(lat_pred: float, lon_pred: float, lat_true: float, lon_true: float) -> float:
    """Абсолютная ошибка по координатам в метрах."""
    return haversine_distance_m(lat_pred, lon_pred, lat_true, lon_true)


def coord_score(
    lat_pred: float,
    lon_pred: float,
    lat_true: float,
    lon_true: float,
    d_max: float = 500.0,
) -> float:
    """Гео-метрика качества по координатам в [0, 1]."""
    if d_max <= 0:
        raise ValueError("d_max должен быть > 0")

    d = coord_error_m(lat_pred, lon_pred, lat_true, lon_true)
    if not math.isfinite(d):
        return 0.0

    score = 1.0 - d / d_max
    return max(0.0, min(1.0, score))


def combined_score(
    a_pred: str,
    a_true: str,
    lat_pred: float,
    lon_pred: float,
    lat_true: float,
    lon_true: float,
    alpha: float = 0.5,
    d_max: float = 500.0,
) -> float:
    """
    Итоговая комбинированная метрика (текст + координаты) в [0, 1].
    """
    if not (0.0 <= alpha <= 1.0):
        raise ValueError("alpha должен быть в [0, 1]")

    s_text = address_text_score(a_pred, a_true)
    s_geo = coord_score(lat_pred, lon_pred, lat_true, lon_true, d_max=d_max)
    return alpha * s_text + (1.0 - alpha) * s_geo


# ============
# МОДЕЛЬ ОТВЕТА
# ============

@dataclass
class AddressObject:
    locality: str
    street: str
    number: str
    lon: float
    lat: float
    score: Optional[float] = None
    district: Optional[str] = None
    suburb: Optional[str] = None
    postcode: Optional[str] = None


# ============
# ЗАГРУЗКА ИЗ БД (re_data)
# ============

def load_addresses_from_db(df):

    if df.empty:
        return df

    # full_address
    if "full_address" not in df.columns:
        locality_col = df["locality"].astype(str) if "locality" in df.columns else ""
        street_col = df["street"].astype(str) if "street" in df.columns else ""
        number_col = df["number"].astype(str) if "number" in df.columns else ""
        parts = []
        if "locality" in df.columns:
            parts.append(locality_col)
        if "street" in df.columns:
            parts.append(street_col)
        if "number" in df.columns:
            parts.append(number_col)
        if parts:
            full = parts[0]
            for extra in parts[1:]:
                full = full + ", " + extra
            df["full_address"] = full
        else:
            df["full_address"] = ""

    # центры улиц
    if "street" in df.columns and not df.empty:
        street_centers = df.groupby("street").agg({"lat": "mean", "lon": "mean"}).reset_index()
        street_centers.columns = ["street", "street_center_lat", "street_center_lon"]
        df = df.merge(street_centers, on="street", how="left", suffixes=("", "_merged"))
        df["street_center_lat"] = df["street_center_lat"].fillna(df["lat"])
        df["street_center_lon"] = df["street_center_lon"].fillna(df["lon"])
    else:
        df["street_center_lat"] = df["lat"] if "lat" in df.columns else None
        df["street_center_lon"] = df["lon"] if "lon" in df.columns else None

    return df


# ============
# ГЕОКОДЕРЫ
# ============

class BaselineGeocoder:
    def __init__(self, df: pd.DataFrame):
        self.df = df.copy()
        if "full_address_norm" not in self.df.columns:
            self.df["full_address_norm"] = self.df["full_address"].apply(normalize_text)

    def geocode(self, query: str, top_k: int = 5) -> Dict[str, Any]:
        q_norm = normalize_text(query)
        if not q_norm:
            return {"searched_address": query, "objects": []}

        mask = self.df["full_address_norm"].str.contains(q_norm, na=False)
        candidates = self.df[mask].head(top_k)

        objects: List[Dict[str, Any]] = []
        for _, row in candidates.iterrows():
            obj = AddressObject(
                locality=row.get("locality", ""),
                street=row.get("street", ""),
                number=row.get("number", ""),
                lon=float(row["lon"]),
                lat=float(row["lat"]),
                score=None,
                district=row.get("district") if pd.notna(row.get("district")) else None,
                suburb=row.get("suburb") if pd.notna(row.get("suburb")) else None,
                postcode=row.get("postcode") if pd.notna(row.get("postcode")) else None,
            )
            objects.append(asdict(obj))

        return {"searched_address": query, "objects": objects}


class ImprovedGeocoder:
    def __init__(self, df: pd.DataFrame):
        self.df = df.copy()
        if "full_address_norm" not in self.df.columns:
            self.df["full_address_norm"] = self.df["full_address"].apply(normalize_text)
        if "street_norm" not in self.df.columns:
            self.df["street_norm"] = self.df["street"].apply(normalize_street_for_matching)
        # каноническая форма адреса для сравнения полного адреса
        if "full_address_canon" not in self.df.columns:
            self.df["full_address_canon"] = self.df["full_address"].apply(
                normalize_address_for_similarity
            )

    def _apply_core_token_filter(self, df: pd.DataFrame, q_norm: str) -> pd.DataFrame:
        """
        Дополнительный быстрый фильтр по "ключевому" токену из запроса.
        Ускоряет случаи, когда фильтр по улице не сработал или дал слишком много кандидатов.
        """
        tokens = q_norm.split()
        core_token = None
        for t in tokens:
            if not t:
                continue
            if t in ADDRESS_STOP_WORDS:
                continue
            if t.isdigit():
                continue
            if len(t) < 3:
                continue
            core_token = t
            break

        if core_token:
            df2 = df[df["full_address_norm"].str.contains(core_token, na=False)]
            if not df2.empty:
                return df2
        return df

    def geocode(
        self,
        query: str,
        top_k: int = 5,
        score_threshold: float = 0.1,
    ) -> Dict[str, Any]:
        parsed = parse_query(query)
        q_norm = parsed["q_norm"]
        q_street_norm = parsed["street_query_norm"]
        q_house = parsed["house_query_norm"]

        if not q_norm:
            return {"searched_address": query, "objects": []}

        df = self.df

        # 1) Мягкий фильтр по улице с фолбэком:
        if q_street_norm:
            parts = q_street_norm.split()
            # Берём "самое содержательное" слово: самое длинное среди частей улицы
            token = max(parts, key=len) if parts else ""
            if token:
                df_filtered = df[df["street_norm"].str.contains(token, na=False)]
                if not df_filtered.empty:
                    df = df_filtered

        # 1.1) Дополнительный быстрый фильтр по "ядру" запроса,
        # если после уличного фильтра кандидатов всё ещё слишком много
        if len(df) > 5000:  # порог можно подвинуть
            df = self._apply_core_token_filter(df, q_norm)

        # каноническая форма запроса для сравнения полного адреса
        q_addr_canon = normalize_address_for_similarity(query)

        # 2) Считаем скоры
        scores_full: List[float] = []
        scores_house: List[float] = []
        scores_street: List[float] = []
        scores_geo: List[float] = []

        for _, row in df.iterrows():
            # полный адрес: сравнение без мусора и с инвариантностью к порядку слов
            a_canon = row["full_address_canon"]
            s_full = similarity_levenshtein(q_addr_canon, a_canon)

            # номер дома (учитывает к2/с3, если они часть number)
            s_house = housenumber_similarity(q_house, row.get("number", ""))

            # улица: нормализованная без "ул.", "проспект" и т.п.
            if q_street_norm:
                s_street = similarity_levenshtein(q_street_norm, row["street_norm"])
            else:
                s_street = 0.0

            # гео-бонус: близость к центру улицы
            s_geo = geo_street_center_bonus(
                lat=row["lat"],
                lon=row["lon"],
                center_lat=row.get("street_center_lat"),
                center_lon=row.get("street_center_lon"),
                d_max=2000.0,
            )

            scores_full.append(s_full)
            scores_house.append(s_house)
            scores_street.append(s_street)
            scores_geo.append(s_geo)

        df = df.copy()
        df["score_full"] = scores_full
        df["score_house"] = scores_house
        df["score_street"] = scores_street
        df["score_geo"] = scores_geo

        # 3) Итоговый скор
        alpha = 0.45  # улица
        beta = 0.30   # номер
        gamma = 0.15  # полный адрес
        delta = 0.10  # гео-бонус

        df["score_final"] = (
            alpha * df["score_street"]
            + beta * df["score_house"]
            + gamma * df["score_full"]
            + delta * df["score_geo"]
        )

        # Дополнительный бонус, если и улица, и дом совпали хорошо
        if q_house:
            mask_strong = (df["score_street"] >= 0.8) & (df["score_house"] >= 0.8)
            df.loc[mask_strong, "score_final"] = (
                df.loc[mask_strong, "score_final"] + 0.05
            ).clip(upper=1.0)

        # кандидатов с очень низкой схожестью улицы режем сильнее
        if q_street_norm:
            df = df[df["score_street"] >= 0.3]

        candidates = (
            df[df["score_final"] >= score_threshold]
            .sort_values("score_final", ascending=False)
            .head(top_k)
        )

        objects: List[Dict[str, Any]] = []
        for _, row in candidates.iterrows():
            obj = AddressObject(
                locality=row.get("locality", ""),
                street=row.get("street", ""),
                number=row.get("number", ""),
                lon=float(row["lon"]),
                lat=float(row["lat"]),
                score=float(row["score_final"]),
                district=row.get("district") if pd.notna(row.get("district")) else None,
                suburb=row.get("suburb") if pd.notna(row.get("suburb")) else None,
                postcode=row.get("postcode") if pd.notna(row.get("postcode")) else None,
            )
            objects.append(asdict(obj))

        return {"searched_address": query, "objects": objects}


# ============
# CLI
# ============

def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Геокодер по адресам из PostgreSQL (таблица re_data)."
    )
    parser.add_argument(
        "--mode", choices=["baseline", "improved"], default="improved",
        help="Режим геокодера"
    )
    parser.add_argument(
        "--max-rows", type=int, default=None,
        help="Ограничить число строк для отладки"
    )
    args = parser.parse_args()

    df = load_addresses_from_db(df)

    if args.max_rows is not None and not df.empty:
        df = df.head(args.max_rows)

    print(f"Загружено записей: {len(df)}")
    if not df.empty:
        print(df.head(5)[["full_address", "lon", "lat"]].to_string(index=False))

    geocoder = BaselineGeocoder(df) if args.mode == "baseline" else ImprovedGeocoder(df)

    print("\nГеокодер готов. Вводи адрес (пустой ввод — выход).")
    while True:
        try:
            query = input("\nАдрес: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nВыход.")
            break

        if not query:
            print("Выход.")
            break

        result = geocoder.geocode(query, top_k=5)
        print("Результат:")
        print(result)


if __name__ == "__main__":
    main()