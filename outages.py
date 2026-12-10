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


VB_URL = "https://vb.ua/svitlo/chernivetska-oblast/chernivtsi/"
_IV = re.compile(r"(\d{1,2}:\d{2})\s*[–—-]\s*(\d{1,2}:\d{2})(\s*·?\s*можлив\w*)?", re.I)


def _slot(hhmm):
    h, m = map(int, hhmm.split(":"))
    return min(48, h * 2 + (1 if m >= 30 else 0))


def parse_vb_text(text, queues):
    """Текст сторінки vb.ua → {черга: [список днів по 48 слотів]}.

    Формат: «Черга 3 … 06:00–08:00 08:00–08:30 · можливе 12:30–14:30 …»
    Інтервал з «· можливе» після нього — можливе відключення, без — заплановане.
    Якщо «Черга N» з інтервалами трапляється двічі — це сьогодні і завтра.
    """
    marks = list(re.finditer(r"Черга\s+(\d+(?:\.\d+)?)\b", text))
    out = {q: [] for q in queues}
    for i, m in enumerate(marks):
        q = m.group(1)
        if q not in out:
            continue
        seg = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        ivs = list(_IV.finditer(seg))
        if not ivs and not re.search(r"без відключень|відключень немає|не заплановано", seg, re.I):
            continue
        slots = [ON] * 48
        for iv in ivs:
            a, b = _slot(iv.group(1)), _slot(iv.group(2))
            st = MAYBE if iv.group(3) else OFF
            for k in range(a, b):
                if st == OFF or slots[k] != OFF:
                    slots[k] = st
        out[q].append(slots)
    return out


def _from_vb(queues, today):
    r = requests.get(VB_URL, headers=HEADERS, timeout=25)
    r.raise_for_status()
    r.encoding = "utf-8"
    soup = BeautifulSoup(r.text, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = soup.get_text(" ", strip=True)
    per_queue = parse_vb_text(text, queues)
    return r.text, per_queue


def _build(per_queue, dates, today):
    n_days = max((len(v) for v in per_queue.values()), default=0)
    days = []
    for i in range(min(n_days, 2)):
        day = dates[i] if i < len(dates) else today + dt.timedelta(days=i)
        days.append({"date": day,
                     "queues": {q: (rows[i] if i < len(rows) else None) for q, rows in per_queue.items()}})
    return days


def get_outages(queues, today: dt.date):
    res = {"ok": False, "days": [], "error": None, "raw_html": None, "source": None}
    errors = []

    # 1) сайт Чернівціобленерго
    try:
        r = requests.get(URL, headers=HEADERS, timeout=25)
        r.raise_for_status()
        r.encoding = r.apparent_encoding or "utf-8"
        res["raw_html"] = r.text
        soup = BeautifulSoup(r.text, "html.parser")
        per_queue = {q: _find_rows(soup, q) for q in queues}
        if any(per_queue.values()):
            dates = [d for d in _page_dates(soup) if d >= today]
            res.update(ok=True, days=_build(per_queue, dates, today), source="oblenergo.cv.ua")
            return res
        errors.append("обленерго: не розпізнано")
    except requests.HTTPError as e:
        errors.append(f"обленерго: HTTP {e.response.status_code if e.response is not None else '?'}")
    except Exception as e:
        errors.append(f"обленерго: {type(e).__name__}")

    # 2) запасне джерело vb.ua (дублює графік Чернівціобленерго)
    try:
        raw, per_queue = _from_vb(queues, today)
        res["raw_html"] = raw
        if any(per_queue.values()):
            res.update(ok=True, days=_build(per_queue, [], today), source="vb.ua")
            return res
        errors.append("vb.ua: не розпізнано")
    except requests.HTTPError as e:
        errors.append(f"vb.ua: HTTP {e.response.status_code if e.response is not None else '?'}")
    except Exception as e:
        errors.append(f"vb.ua: {type(e).__name__}")

    res["error"] = "; ".join(errors)
    return res
