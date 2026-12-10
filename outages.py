"""Графік погодинних відключень (ГПВ) Чернівціобленерго для обраних черг.

Парсер навмисно «всеїдний»: шукає на сторінці рядок з підписом черги (напр. «3», «Черга 3», «Група 3»),
бере 24 або 48 клітинок поруч і класифікує їх за класом / стилем / текстом.
Сира сторінка щоразу зберігається в out/debug/shutdowns.html — якщо сайт змінить
розмітку, по ній легко підлаштувати парсер.
"""
import re
import datetime as dt

import requests
from bs4 import BeautifulSoup, Tag

URL = "https://oblenergo.cv.ua/shutdowns/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "uk-UA,uk;q=0.9",
}

ON, OFF, MAYBE, UNKNOWN = "on", "off", "maybe", "?"

# Точні текстові позначки в клітинках
TEXT_OFF = {"в", "x", "х", "×", "0", "off", "вимк", "відкл"}
TEXT_ON = {"з", "1", "+", "on", "вкл", "увімк"}
TEXT_MAYBE = {"мз", "мв", "?", "~", "м", "можл", "maybe"}

# Підрядки в class / style / title
KW_MAYBE = ("maybe", "possib", "probab", "можлив", "grey", "gray", "yellow", "orange", "warn")
KW_OFF = ("off", "outage", "vidkl", "vykl", "відкл", "вимк", "red", "black", "danger", "no-power", "nopower")
KW_ON = ("on", "green", "power", "success", "включ", "увімк", "заживл")


def _color_state(style: str):
    m = re.search(r"background(?:-color)?\s*:\s*(#[0-9a-f]{3,6}|rgba?\([^)]*\))", style, re.I)
    if not m:
        return None
    c = m.group(1).lower()
    if c.startswith("#"):
        h = c[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    else:
        nums = [int(float(x)) for x in re.findall(r"[\d.]+", c)[:3]]
        if len(nums) < 3:
            return None
        r, g, b = nums
    if r > 180 and g < 120 and b < 120:
        return OFF
    if g > 150 and r < 150:
        return ON
    if r > 180 and g > 150 and b < 120:
        return MAYBE  # жовтий
    if abs(r - g) < 20 and abs(g - b) < 20 and 90 < r < 230:
        return MAYBE  # сірий
    if r < 60 and g < 60 and b < 60:
        return OFF
    return None


def classify(cell: Tag) -> str:
    text = cell.get_text(" ", strip=True).lower()
    if text in TEXT_MAYBE:
        return MAYBE
    if text in TEXT_OFF:
        return OFF
    if text in TEXT_ON:
        return ON
    attrs = " ".join(
        [cell.name or ""]
        + (cell.get("class") or [])
        + [str(cell.get(a, "")) for a in ("title", "data-state", "data-status", "data-type")]
    ).lower()
    style = str(cell.get("style", ""))
    for kws, st in ((KW_MAYBE, MAYBE), (KW_OFF, OFF)):
        if any(k in attrs for k in kws):
            return st
    if any(re.search(rf"(^|[\s_-]){k}($|[\s_-])", attrs) for k in KW_ON):
        return ON
    col = _color_state(style)
    if col:
        return col
    # теги-маркери, які інколи використовують у таблицях ГПВ
    return {"u": OFF, "s": MAYBE, "o": ON, "b": OFF}.get(cell.name, UNKNOWN)


def _labels(queue: str):
    labels = [queue]
    m = re.fullmatch(r"(\d+)\.(\d+)", queue)
    if m:  # стара наскрізна нумерація 1..12: 3.1 -> 5, 3.2 -> 6
        labels.append(str((int(m.group(1)) - 1) * 2 + int(m.group(2))))
    return labels


def _find_rows(soup: BeautifulSoup, queue: str):
    """Повертає список рядків (по 48 станів) у порядку появи на сторінці."""
    for label in _labels(queue):
        pat = re.compile(rf"^\s*(черга|група|гр\.?)?\s*{re.escape(label)}\s*(черга|група)?\s*$", re.I)
        rows = []
        for node in soup.find_all(string=pat):
            el = node.parent
            for anc in [el] + list(el.parents)[:4]:
                cands = [c for c in anc.find_all(recursive=False) if isinstance(c, Tag)]
                cands = [c for c in cands if not c.find(string=pat) and c is not el]
                if len(cands) not in (24, 48):
                    cands = [c for c in anc.find_all("td") if not c.find(string=pat)]
                if len(cands) in (24, 48):
                    states = [classify(c) for c in cands]
                    if states.count(UNKNOWN) <= len(states) * 0.2:
                        if len(states) == 24:
                            states = [s for s in states for _ in (0, 1)]
                        rows.append(states)
                    break
        if rows:
            return rows
    return []


def _page_dates(soup: BeautifulSoup):
    found = []
    for m in re.finditer(r"\b(\d{2})\.(\d{2})\.(\d{4})\b", soup.get_text(" ")):
        try:
            d = dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        if d not in found:
            found.append(d)
    return found


def get_outages(queues, today: dt.date):
    res = {"ok": False, "days": [], "error": None, "raw_html": None}
    try:
        r = requests.get(URL, headers=HEADERS, timeout=25)
        r.raise_for_status()
        r.encoding = r.apparent_encoding or "utf-8"
        res["raw_html"] = r.text
    except Exception as e:  # сайт недоступний / геоблок
        res["error"] = f"сайт обленерго недоступний ({type(e).__name__})"
        return res

    soup = BeautifulSoup(res["raw_html"], "html.parser")
    per_queue = {q: _find_rows(soup, q) for q in queues}
    n_days = max((len(v) for v in per_queue.values()), default=0)
    if n_days == 0:
        res["error"] = "не вдалося розпізнати графік (див. debug/shutdowns.html)"
        return res

    dates = [d for d in _page_dates(soup) if d >= today][:n_days]
    for i in range(min(n_days, 2)):
        day = dates[i] if i < len(dates) else today + dt.timedelta(days=i)
        res["days"].append({
            "date": day,
            "queues": {q: (rows[i] if i < len(rows) else None) for q, rows in per_queue.items()},
        })
    res["ok"] = True
    return res
