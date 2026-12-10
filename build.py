"""Збирає out/index.html — дашборд 600x800 для PocketBook Touch.

Змінні середовища:
  QUEUES        черги через кому, за замовчуванням "3"
  ALERTS_TOKEN  токен alerts.in.ua (необов'язково; без нього — ubilling.net.ua)
  SYMBOLS       пари Binance через кому, за замовчуванням "TIAUSDT,ARBUSDT,TRUMPUSDT"
  MOCK=1        тестові дані без інтернету
"""
import os
import json
import re
import html
import datetime as dt
from zoneinfo import ZoneInfo

import requests

from outages import get_outages, ON, OFF, MAYBE

TZ = ZoneInfo("Europe/Kyiv")
LAT, LON = 48.2915, 25.9403          # Чернівці
OBLAST_UID = 26                       # Чернівецька область в alerts.in.ua
OBLAST_NAME = "Чернівецька область"
SYMBOLS = [x.strip().upper() for x in os.getenv("SYMBOLS", "TIAUSDT,ARBUSDT,TRUMPUSDT").split(",") if x.strip()]
QUEUES = [q.strip() for q in os.getenv("QUEUES", "3").split(",") if q.strip()]
MOCK = os.getenv("MOCK") == "1"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
UA = {"User-Agent": "pocketbook-dashboard/1.0"}

DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]
DAYS_FULL = ["понеділок", "вівторок", "середа", "четвер", "п'ятниця", "субота", "неділя"]
MONTHS = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня",
          "серпня", "вересня", "жовтня", "листопада", "грудня"]

WMO = {
    0: "Ясно", 1: "Переважно ясно", 2: "Мінлива хмарність", 3: "Хмарно",
    45: "Туман", 48: "Туман, ожеледь", 51: "Мряка", 53: "Мряка", 55: "Сильна мряка",
    56: "Крижана мряка", 57: "Крижана мряка", 61: "Невеликий дощ", 63: "Дощ",
    65: "Сильний дощ", 66: "Крижаний дощ", 67: "Крижаний дощ", 71: "Невеликий сніг",
    73: "Сніг", 75: "Сильний сніг", 77: "Снігова крупа", 80: "Злива", 81: "Злива",
    82: "Сильна злива", 85: "Снігопад", 86: "Сильний снігопад", 95: "Гроза",
    96: "Гроза з градом", 99: "Гроза з градом",
}


def t(v):
    v = round(v)
    return f"{v:+d}" if v else "0"


def log(*a):
    print("[build]", *a, flush=True)


# ---------------- погода ----------------
def get_weather():
    r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=20, params={
        "latitude": LAT, "longitude": LON, "timezone": "Europe/Kyiv",
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
        "hourly": "temperature_2m,precipitation_probability,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "wind_speed_unit": "ms", "forecast_days": 3,
    })
    r.raise_for_status()
    return r.json()


# ---------------- тривоги ----------------
def get_alert():
    """Стан тривоги зараз. Час початку/відбою визначаємо самі (див. track_alert)."""
    res = {"active": None, "partial": False, "started": None}
    token = os.getenv("ALERTS_TOKEN")
    if token:
        try:
            r = requests.get(f"https://api.alerts.in.ua/v1/iot/active_air_raid_alerts/{OBLAST_UID}.json",
                             params={"token": token}, headers=UA, timeout=15)
            r.raise_for_status()
            s = str(r.json()).strip('"')
            res["active"], res["partial"] = s in ("A", "P"), s == "P"
            if res["active"]:  # точний час початку
                r = requests.get("https://api.alerts.in.ua/v1/alerts/active.json",
                                 params={"token": token}, headers=UA, timeout=15)
                r.raise_for_status()
                for a in r.json().get("alerts", []):
                    if str(a.get("location_oblast_uid")) == str(OBLAST_UID) and a.get("alert_type") == "air_raid":
                        t = dt.datetime.fromisoformat(a["started_at"].replace("Z", "+00:00")).astimezone(TZ)
                        if res["started"] is None or t < res["started"]:
                            res["started"] = t
        except Exception as e:
            log("alerts.in.ua:", e)
    if res["active"] is None:
        try:
            r = requests.get("https://ubilling.net.ua/aerialalerts/", headers=UA, timeout=15)
            r.raise_for_status()
            st = r.json().get("states", {}).get(OBLAST_NAME)
            if st is not None:
                res["active"] = bool(st.get("alertnow"))
        except Exception as e:
            log("ubilling:", e)
    return res


def state_url():
    dom = os.getenv("PAGES_DOMAIN")
    if dom:
        return f"http://{dom}/state.json"
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}/state.json"
    return None


def load_state():
    url = state_url()
    if not url:
        return {}
    try:
        r = requests.get(url, headers=UA, timeout=10, params={"t": int(dt.datetime.now().timestamp())})
        return r.json() if r.ok else {}
    except Exception as e:
        log("state:", e)
        return {}


def track_alert(alert, prev, now):
    """Запам'ятовує момент зміни стану: початок тривоги або відбій (точність ~10 хв)."""
    if alert["active"] is None:
        return prev.get("alert", {})
    p = prev.get("alert") or {}
    if alert.get("started"):
        since = alert["started"].isoformat()
    elif p.get("active") == alert["active"]:
        since = p.get("since")          # стан не змінився — тримаємо попередній час
    elif "active" in p:
        since = now.isoformat()         # стан змінився з минулого запуску
    else:
        since = None                    # перший запуск — час невідомий
    return {"active": alert["active"], "since": since}


def fmt_since(iso, now):
    if not iso:
        return None
    t = dt.datetime.fromisoformat(iso).astimezone(TZ)
    return f"{t:%H:%M}" if t.date() == now.date() else f"{t:%d.%m %H:%M}"


# ---------------- крипта ----------------
# data-api.binance.vision — публічні ринкові дані Binance без геоблоку (сервери GitHub у США)
BINANCE_HOSTS = ("https://data-api.binance.vision", "https://api.binance.com")


def get_crypto():
    import json
    for host in BINANCE_HOSTS:
        try:
            r = requests.get(f"{host}/api/v3/ticker/24hr", headers=UA, timeout=15,
                             params={"symbols": json.dumps(SYMBOLS, separators=(",", ":")),
                                     "type": "MINI"})
            r.raise_for_status()
            by = {x["symbol"]: x for x in r.json()}
            out = []
            for sym in SYMBOLS:
                x = by.get(sym)
                if not x:
                    continue
                last, opn = float(x["lastPrice"]), float(x["openPrice"])
                out.append({"symbol": sym, "price": last,
                            "change": (last / opn - 1) * 100 if opn else 0.0,
                            "high": float(x["highPrice"]), "low": float(x["lowPrice"])})
            return out
        except Exception as ex:
            log(f"binance {host}:", ex)
    return None


def fmt_price(v):
    if v >= 100:
        return f"{v:,.2f}".replace(",", " ")
    if v >= 1:
        return f"{v:.3f}"
    return f"{v:.4f}"


# ---------------- графік: допоміжне ----------------
def slot_time(i):
    return f"{i // 2:02d}:{30 if i % 2 else 0:02d}" if i < 48 else "24:00"


def intervals(slots, states=(OFF,)):
    out, start = [], None
    for i, s in enumerate(slots + [None]):
        if s in states and start is None:
            start = i
        elif s not in states and start is not None:
            out.append((start, i))
            start = None
    return out


def status_line(slots, now):
    i = now.hour * 2 + (1 if now.minute >= 30 else 0)
    cur = slots[i]
    j = i
    while j < 48 and slots[j] == cur:
        j += 1
    until = slot_time(j) if j < 48 else "кінця доби"
    if cur == OFF:
        return f"<b>Світла НЕМАЄ</b> до {until}"
    if cur == MAYBE:
        return f"Можливе відключення до {until}"
    nxt = [a for a, b in intervals(slots) if a > i]
    return "Світло є" + (f", відключення о {slot_time(nxt[0])}" if nxt else ", відключень більше немає")


def timeline(slots, now_idx=None):
    cells = []
    for i, s in enumerate(slots):
        cls = {OFF: "o", MAYBE: "m"}.get(s, "n")
        if i == now_idx:
            cls += " now"
        cells.append(f'<td class="{cls}"></td>')
    labels = "".join(f'<td colspan="6" class="hl">{h:02d}</td>' for h in range(0, 24, 3))
    return f'<table class="tl"><tr>{"".join(cells)}</tr><tr>{labels}</tr></table>'


def fmt_intervals(slots):
    iv = intervals(slots, (OFF,))
    mb = intervals(slots, (MAYBE,))
    txt = ", ".join(f"{slot_time(a)}–{slot_time(b)}" for a, b in iv) or "без відключень"
    if mb:
        txt += " · можл.: " + ", ".join(f"{slot_time(a)}–{slot_time(b)}" for a, b in mb)
    return txt


# ---------------- рендер ----------------
CSS = """
body{margin:0;padding:10px 12px;font-family:sans-serif;color:#000;background:#fff;width:576px}
table{border-collapse:collapse}
.clock{font-size:104px;font-weight:bold;line-height:96px}
.date{font-size:26px}
.upd{font-size:15px;color:#444;text-align:right}
.alert{margin:8px 0;padding:6px 10px;font-size:26px;border:3px solid #000}
.alert.on{background:#000;color:#fff;font-size:36px;font-weight:bold}
.temp{font-size:60px;font-weight:bold;line-height:60px}
.wdesc{font-size:22px}
.small{font-size:17px}
.hrs td{font-size:18px;text-align:center;padding:2px 6px;border-left:1px solid #999}
.days td{font-size:19px;padding:2px 8px;border-left:1px solid #999}
h2{font-size:22px;margin:10px 0 2px 0;border-top:2px solid #000;padding-top:6px}
.st{font-size:22px}
.tl{width:576px;margin-top:4px;table-layout:fixed}
.tl td{height:22px;border:1px solid #000;padding:0}
.tl td.o{background:#000}
.tl td.m{background:#aaa}
.tl td.now{border-top:5px solid #000;border-bottom:5px solid #000}
.tl td.hl{height:auto;border:0;font-size:14px;text-align:left}
.iv{font-size:17px}
.cr{width:576px;margin-top:2px}
.cr td{font-size:22px;padding:3px 4px;border-bottom:1px solid #999}
.cr td.sym{font-weight:bold}
.cr td.num{text-align:right}
.cr td.hl2{font-size:15px;text-align:right;color:#333}
.err{font-size:17px;border:1px dashed #000;padding:4px}
"""

JS = """
function p(n){return n<10?'0'+n:''+n}
function tick(){try{var d=new Date();document.getElementById('clk').innerHTML=p(d.getHours())+':'+p(d.getMinutes());}catch(e){}}
tick();setInterval(tick,20000);
setTimeout(function(){location.replace(location.pathname+'?t='+new Date().getTime());},300000);
"""


def render(now, weather, alert, outages, crypto=None):
    e = html.escape
    parts = []

    # годинник
    date_txt = f"{DAYS_FULL[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}"
    parts.append(f'<table width="100%"><tr><td class="clock" id="clk">{now:%H:%M}</td>'
                 f'<td valign="bottom" align="right"><div class="date">{date_txt}</div>'
                 f'<div class="upd">дані: {now:%H:%M}</div></td></tr></table>')

    # тривога
    if alert["active"] is None:
        parts.append('<div class="alert">Тривоги: немає даних</div>')
    elif alert["active"]:
        ts = fmt_since(alert.get("since"), now)
        since = f" з {ts}" if ts else ""
        kind = " (частина області)" if alert.get("partial") else ""
        parts.append(f'<div class="alert on">ПОВІТРЯНА ТРИВОГА{since}{kind}</div>')
    else:
        ts = fmt_since(alert.get("since"), now)
        since = f" (відбій {ts})" if ts else ""
        parts.append(f'<div class="alert">Тривоги немає{since}</div>')

    # погода
    if weather:
        c, h, d = weather["current"], weather["hourly"], weather["daily"]
        desc = WMO.get(c["weather_code"], "")
        cur = (f'<td><div class="temp">{t(c["temperature_2m"])}°</div></td>'
               f'<td style="padding-left:12px"><div class="wdesc">{e(desc)}</div>'
               f'<div class="small">відчув. {t(c["apparent_temperature"])}° · вітер {c["wind_speed_10m"]:.0f} м/с'
               f' · вол. {c["relative_humidity_2m"]}%</div></td>')
        # наступні години (кожні 3 год)
        times = [dt.datetime.fromisoformat(t).replace(tzinfo=TZ) for t in h["time"]]
        start = next((i for i, t in enumerate(times) if t > now), 0)
        idx = [start + k * 3 for k in range(5) if start + k * 3 < len(times)]
        hrs = "".join(f'<td>{times[i]:%H}:00<br><b>{t(h["temperature_2m"][i])}°</b><br>'
                      f'{h["precipitation_probability"][i] or 0}%</td>' for i in idx)
        days = ""
        for k in range(min(3, len(d["time"]))):
            day = dt.date.fromisoformat(d["time"][k])
            name = "Сьогодні" if k == 0 else ("Завтра" if k == 1 else DAYS[day.weekday()])
            days += (f'<td><b>{name}</b> {t(d["temperature_2m_min"][k])}…{t(d["temperature_2m_max"][k])}°'
                     f'<br>{e(WMO.get(d["weather_code"][k], ""))}, {d["precipitation_probability_max"][k] or 0}%</td>')
        parts.append(f'<table><tr>{cur}</tr></table>'
                     f'<table class="hrs" style="margin-top:4px"><tr>{hrs}</tr></table>'
                     f'<table class="days" style="margin-top:4px"><tr>{days}</tr></table>')
    else:
        parts.append('<div class="err">Погода: немає даних</div>')

    # світло
    if outages["ok"]:
        now_idx = now.hour * 2 + (1 if now.minute >= 30 else 0)
        for qi, q in enumerate(QUEUES):
            today = outages["days"][0]["queues"].get(q) if outages["days"] else None
            parts.append(f'<h2>Світло · група {e(q)}</h2>')
            if not today:
                parts.append('<div class="err">Група не знайдена на сторінці обленерго</div>')
                continue
            parts.append(f'<div class="st">{status_line(today, now)}</div>')
            parts.append(timeline(today, now_idx))
            parts.append(f'<div class="iv">Сьогодні: {fmt_intervals(today)}</div>')
            if len(outages["days"]) > 1:
                tm = outages["days"][1]["queues"].get(q)
                if tm:
                    parts.append(f'<div class="iv">Завтра: {fmt_intervals(tm)}</div>')
        parts.append(f'<div class="upd" style="text-align:left">джерело: {e(outages.get("source") or "")}</div>')
    else:
        parts.append('<h2>Світло</h2>')
        parts.append(f'<div class="err">Графік: {e(outages.get("error") or "немає даних")}</div>')

    # крипта
    parts.append('<h2>Крипта · USDT</h2>')
    if crypto:
        rows = ""
        for c in crypto:
            ch = c["change"]
            arrow = ""  # без ▲▼: старий браузер рідера може не мати цих гліфів
            chs = f'<b>{arrow}{ch:+.2f}%</b>' if abs(ch) >= 5 else f'{arrow}{ch:+.2f}%'
            rows += (f'<tr><td class="sym">{e(c["symbol"].replace("USDT", ""))}</td>'
                     f'<td class="num">{fmt_price(c["price"])}</td>'
                     f'<td class="num">{chs}</td>'
                     f'<td class="hl2">{fmt_price(c["low"])}–{fmt_price(c["high"])}</td></tr>')
        parts.append(f'<table class="cr">{rows}</table>')
    else:
        parts.append('<div class="err">Крипта: немає даних</div>')

    body = "\n".join(parts)
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=600">'
            f'<meta http-equiv="refresh" content="330">'
            f'<title>Дашборд</title><style>{CSS}</style></head>'
            f'<body>{body}<script>{JS}</script></body></html>')


# ---------------- тестові дані ----------------
def mock(now):
    hours = [(now.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=k)) for k in range(48)]
    weather = {
        "current": {"temperature_2m": -2.4, "apparent_temperature": -6.1, "weather_code": 71,
                    "wind_speed_10m": 4.2, "relative_humidity_2m": 88},
        "hourly": {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in hours],
                   "temperature_2m": [-2 - (k % 5) for k in range(48)],
                   "precipitation_probability": [(k * 7) % 90 for k in range(48)],
                   "weather_code": [71] * 48},
        "daily": {"time": [(now.date() + dt.timedelta(days=k)).isoformat() for k in range(3)],
                  "weather_code": [71, 3, 0], "temperature_2m_min": [-5, -7, -9],
                  "temperature_2m_max": [-1, 0, -2], "precipitation_probability_max": [80, 20, 0]},
    }
    alert = {"active": True, "partial": False, "since": now.replace(hour=22, minute=14).isoformat()}
    s1 = [ON] * 48
    for a, b in ((12, 17), (32, 38)):
        s1[a:b] = [OFF] * (b - a)
    s1[17] = MAYBE
    s2 = [ON] * 48
    for a, b in ((18, 24), (40, 45)):
        s2[a:b] = [OFF] * (b - a)
    outages = {"ok": True, "days": [
        {"date": now.date(), "queues": {QUEUES[0]: s1}},
        {"date": now.date() + dt.timedelta(days=1), "queues": {QUEUES[0]: s2}},
    ]}
    crypto = [
        {"symbol": "TIAUSDT", "price": 1.734, "change": -3.42, "low": 1.701, "high": 1.812},
        {"symbol": "ARBUSDT", "price": 0.3127, "change": 1.18, "low": 0.3051, "high": 0.3190},
        {"symbol": "TRUMPUSDT", "price": 6.842, "change": 7.65, "low": 6.311, "high": 6.990},
    ]
    return weather, alert, outages, crypto


def main():
    now = dt.datetime.now(TZ)
    os.makedirs(os.path.join(OUT, "debug"), exist_ok=True)
    if MOCK:
        weather, alert, outages, crypto = mock(now)
    else:
        try:
            weather = get_weather()
        except Exception as ex:
            log("weather:", ex)
            weather = None
        alert = get_alert()
        st = track_alert(alert, load_state(), now)
        alert["since"] = st.get("since")
        with open(os.path.join(OUT, "state.json"), "w", encoding="utf-8") as f:
            json.dump({"alert": st, "updated": now.isoformat()}, f, ensure_ascii=False)
        crypto = get_crypto()
        outages = get_outages(QUEUES, now.date())
        if outages.get("source"):
            log("outages source:", outages["source"])
        if outages.get("raw_html"):
            with open(os.path.join(OUT, "debug", "shutdowns.html"), "w", encoding="utf-8") as f:
                f.write(outages["raw_html"])
        log("outages:", "ok" if outages["ok"] else outages["error"])
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(render(now, weather, alert, outages, crypto))
    with open(os.path.join(OUT, ".nojekyll"), "w") as f:
        f.write("")
    log("done", now.isoformat())


if __name__ == "__main__":
    main()
