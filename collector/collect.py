import json, re, sys, datetime, statistics, pathlib
import requests
from bs4 import BeautifulSoup

OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "rates.json"
# Чтобы добавить EUR и CNY: откройте страницу валюты на sia.ru и вставьте ссылку сюда.
# lot: во сколько единиц котируется курс (юань у СИА указан за 10).
SOURCES = {
    "USD": {"url": "https://www.sia.ru/?section=2879&city=270&date=today&useval=268&sort=time&nord=asc", "lot": 1},
    "THB": {"url": "https://www.sia.ru/?section=2846&city=270&date=&useval=1522", "lot": 1},
    # "EUR": {"url": "", "lot": 1},
    # "CNY": {"url": "", "lot": 10},
}
NUM = re.compile(r"\d+[.,]\d+")
TIME = re.compile(r"\b\d{1,2}:\d{2}\b")

def parse(html, lot):
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len(cells) < 3:
            continue
        t = TIME.search(" ".join(cells))
        nums = [float(n.replace(",", ".")) for c in cells if not TIME.search(c) for n in NUM.findall(c)]
        names = [c for c in cells if re.search(r"[А-Яа-яA-Za-z]{3,}", c)]
        if len(nums) < 2 or not t or not names:
            continue
        rows.append({"b": names[0], "a": names[1] if len(names) > 1 else "", "r": round(nums[1] / lot, 4), "t": t.group(0)})
    if rows:
        med = statistics.median(x["r"] for x in rows)
        rows = [x for x in rows if 0.7 * med <= x["r"] <= 1.3 * med]
    return sorted(rows, key=lambda x: x["r"])

def main():
    data = json.loads(OUT.read_text(encoding="utf-8"))
    ok = failed = 0
    for cur, src in SOURCES.items():
        try:
            resp = requests.get(src["url"], headers={"User-Agent": "Mozilla/5.0 (rates-collector)"}, timeout=30)
            html = resp.content.decode("koi8-r", errors="replace")
            if "--debug" in sys.argv:
                (OUT.parent.parent / f"collector/debug_{cur}.html").write_text(html, encoding="utf-8")
            rows = parse(html, src["lot"])
            if len(rows) < 2:
                raise ValueError("таблица не распознана")
            data["home"][cur] = {"sale": rows[0]["r"]}
            data["places"][cur] = rows[:5]
            ok += 1
        except Exception as e:
            print(f"{cur}: ошибка {e}", file=sys.stderr)
            failed += 1
    if ok:
        data["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(1 if failed else 0)

main()
