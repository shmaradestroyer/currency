import time, json, re, sys, datetime, statistics, pathlib
import requests
from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "rates.json"
UA = {"User-Agent": "Mozilla/5.0 (rates-collector)"}
# Чтобы добавить EUR и CNY: откройте страницу валюты на sia.ru и вставьте ссылку сюда.
# lot: во сколько единиц котируется курс (юань у СИА указан за 10).
SOURCES = {
    "USD": {"url": "https://www.sia.ru/?section=2879&city=270&date=today&useval=268&sort=time&nord=asc", "lot": 1},
    "THB": {"url": "https://www.sia.ru/?section=2846&city=270&date=&useval=1522", "lot": 1},
    # "EUR": {"url": "", "lot": 1},
    # "CNY": {"url": "", "lot": 10},
}
# --- Таиланд: обменники ---------------------------------------------------
# «Buying Rate» на их сайтах = сколько бат обменник даёт вам за 1 единицу валюты.
THAI_SOURCES = {
    "SuperRich Thailand": "https://www.superrichthailand.com/exchange-rate",
    # Другие обменники (SuperRich 1965, Twelve Victory, Vasu) добавляйте сюда, когда
    # проверите, что у них такая же таблица: валюта, номинал, покупка, продажа.
}
THAI_RANGE = {"USD": (25, 45), "EUR": (30, 55)}  # допустимый курс, для проверки на мусор

GEO = ROOT / "data" / "geo.json"   # координаты банков; можно править руками
NOM = "https://nominatim.openstreetmap.org/search"
BUDGET = [40]                        # не более 40 запросов к геокодеру за запуск

def geocode(q):
    r = requests.get(NOM, params={"q": q + ", Иркутск", "format": "json", "limit": 1,
                                  "viewbox": "103.9,52.5,104.7,52.1", "bounded": 1},
                     headers={"User-Agent": "currency-rates-site (github.com/shmaradestroyer/currency)"}, timeout=20)
    r.raise_for_status()
    j = r.json()
    return [float(j[0]["lat"]), float(j[0]["lon"])] if j else None

def geo_attach(rows):
    try:
        cache = json.loads(GEO.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    out = []
    for x in rows:
        key = x["b"]
        if key not in cache and BUDGET[0] > 0:
            words, pos = key.split(), None
            for i in range(min(3, len(words))):   # если с названием банка не нашлось, пробуем без первых слов
                if BUDGET[0] <= 0:
                    break
                BUDGET[0] -= 1
                time.sleep(1.1)
                try:
                    pos = geocode(" ".join(words[i:]))
                except Exception:
                    pos = False
                    break
                if pos:
                    break
            if pos is not False:
                cache[key] = pos                 # None = адрес не нашёлся
        p = cache.get(key)
        if p:
            out.append({**x, "lat": p[0], "lon": p[1]})
    GEO.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return out

NUM = re.compile(r"\d+[.,]\d+")
TIME = re.compile(r"\b\d{1,2}:\d{2}\b")

def clean_name(blob):
    blob = re.split(r"erid:\S+|Реклама\.?", blob)[-1]
    blob = re.split(r"(?:закрыто|открыто|круглосуточно|до \d{1,2}:\d{2})", blob)[0]
    for _ in range(3):
        blob = re.sub(r"\([^()]*\)", "", blob)
    blob = re.sub(r"\+7[\d\s\-()]{9,}|8[\s-]?\(?\d{3,4}\)?[\d\s\-]{5,}|\(\d{3,5}\)[\d\s\-]{5,}", "", blob)
    blob = re.sub(r"\s+", " ", blob).strip(" ,.-")
    if len(blob) > 70:
        blob = blob[-70:].split(" ", 1)[-1]
    return blob

def parse(html, cur, lot):
    """Ищем по тексту страницы строки вида «от 1 USD 82.50 84.20 29.12.26 / 08:06»:
    перед каждой стоит название банка и адрес. Подходит и для таблиц, и для блоков."""
    text = re.sub(r"\s+", " ", BeautifulSoup(html, "html.parser").get_text(" ", strip=True))
    pat = re.compile(r"(?:от\s+)?(\d[\d ]*?)(?:\s*-\s*\d[\d ]*?)?\s+" + cur +
                     r"\s+(\d+[.,]\d+)\s+(\d+[.,]\d+)\s+\d{2}\.\d{2}\.\d{2}\s*/\s*(\d{1,2}:\d{2})")
    banks, prev = [], 0
    for m in pat.finditer(text):
        blob = text[prev:m.start()]
        prev = m.end()
        lo = int(m.group(1).replace(" ", ""))
        sale = float(m.group(3).replace(",", ".")) / lot
        if len(blob.strip()) < 3 and banks:
            banks[-1]["lots"].append((lo, sale))
        else:
            banks.append({"b": clean_name(blob), "t": m.group(4), "lots": [(lo, sale)]})
    rows = []
    for x in banks:
        small = [s for lo, s in x["lots"] if lo <= 1000] or [s for _, s in x["lots"]]
        if x["b"]:
            rows.append({"b": x["b"], "a": "Иркутск", "r": round(min(small), 4), "t": x["t"]})
    if rows:
        med = statistics.median(x["r"] for x in rows)
        rows = [x for x in rows if 0.7 * med <= x["r"] <= 1.3 * med]
    return sorted(rows, key=lambda x: x["r"])

def parse_thai(html):
    soup = BeautifulSoup(html, "html.parser")
    rows = {}
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len(cells) < 4:
            continue
        m = re.match(r"([A-Z]{3})\b", cells[0])
        if not m or m.group(1) not in THAI_RANGE:
            continue
        try:
            buy = float(cells[2].replace(",", ""))
        except ValueError:
            continue
        rows.setdefault(m.group(1), []).append((cells[1].replace(" ", ""), buy))
    return rows

def pick(r):
    # для USD берём купюры по 100, для остальных первую (самую крупную) строку
    return next((b for d, b in r if d.startswith("100") or d.startswith("500-100")), r[0][1])

def collect_thai(data):
    detail, failed = {}, 0
    for name, url in THAI_SOURCES.items():
        try:
            resp = requests.get(url, headers=UA, timeout=30)
            resp.raise_for_status()
            if "--debug" in sys.argv:
                (ROOT / "collector" / "debug_thai.html").write_text(resp.text, encoding="utf-8")
            rates = parse_thai(resp.text)
            found = 0
            for cur, (lo, hi) in THAI_RANGE.items():
                r = rates.get(cur)
                v = pick(r) if r else None
                if v and lo <= v <= hi:
                    notes = [{"d": d, "r": b} for d, b in r][:6]
                    detail.setdefault(cur, []).append({"name": name, "rate": v, "url": url, "notes": notes})
                    found += 1
            if not found:
                raise ValueError("курсы не распознаны")
        except Exception as e:
            print(f"{name}: ошибка {e}", file=sys.stderr)
            failed += 1
    if detail:
        data.setdefault("abroad", {})["THB"] = {c: max(x["rate"] for x in l) for c, l in detail.items()}
        data.setdefault("abroad_detail", {})["THB"] = detail
    return bool(detail), failed

def main():
    data = json.loads(OUT.read_text(encoding="utf-8"))
    ok = failed = 0
    for cur, src in SOURCES.items():
        try:
            resp = requests.get(src["url"], headers=UA, timeout=30)
            html = resp.content.decode("koi8-r", errors="replace")
            if "--debug" in sys.argv:
                (ROOT / "collector" / f"debug_{cur}.html").write_text(html, encoding="utf-8")
            rows = parse(html, cur, src["lot"])
            if len(rows) < 2:
                raise ValueError("таблица не распознана")
            data["home"][cur] = {"sale": rows[0]["r"]}
            data["places"][cur] = rows[:5]
            try:
                data.setdefault("map", {})[cur] = geo_attach(rows)
            except Exception as e:
                print(f"{cur}: карта не обновлена: {e}", file=sys.stderr)
            ok += 1
        except Exception as e:
            print(f"{cur}: ошибка {e}", file=sys.stderr)
            failed += 1
    t_ok, t_failed = collect_thai(data)
    failed += t_failed
    ok += 1 if t_ok else 0
    if ok:
        data["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(1 if failed else 0)

main()
