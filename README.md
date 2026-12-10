# PocketBook-дашборд: годинник · погода · тривоги · світло (Чернівці, група 3)

Сторінка 600×800 для e-ink. GitHub Actions кожні 10 хв збирає дані й публікує
`index.html` на GitHub Pages. Рідер тримає сторінку відкритою в браузері.

| Блок | Джерело |
|---|---|
| Погода | Open-Meteo (без ключа) |
| Тривоги | alerts.in.ua (з токеном) + ubilling.net.ua (резерв, без ключа) |
| Графік світла | oblenergo.cv.ua/shutdowns (група 3) |
| Крипта | Binance (TIA, ARB, TRUMP до USDT), ціна + зміна за 24 год |

## Розгортання (≈5 хв)

1. **Новий репозиторій** на GitHub, напр. `pocketbook-dashboard` — **публічний**
   (GitHub Pages на безкоштовному плані працює лише з публічними).
2. Завантажте всі файли з архіву (Add file → Upload files), включно з папкою
   `.github/workflows`. Якщо веб-інтерфейс не бачить приховану папку — створіть файл
   вручну: Add file → Create new file → ім'я `.github/workflows/dashboard.yml`, вставте вміст.
3. **Settings → Actions → General → Workflow permissions** → *Read and write permissions* → Save.
4. **Actions** → `dashboard` → *Run workflow*. Дочекайтеся зеленої галочки (~1 хв).
5. **Settings → Pages** → Source: *Deploy from a branch*, гілка **`gh-pages`**, папка `/ (root)` → Save.
6. Через 1–2 хв сторінка буде тут: `https://<ваш-логін>.github.io/pocketbook-dashboard/`

### Необов'язково
- **Токен тривог** (точніше й швидше): запит на https://alerts.in.ua/api-request →
  Settings → Secrets and variables → Actions → *New repository secret* `ALERTS_TOKEN`.
- **Інша група**: там же, вкладка *Variables* → `QUEUES` = номер групи (напр. `5`).
  Можна кілька через кому: `3,5`.
- **Інші монети**: змінна `SYMBOLS`, напр. `TIAUSDT,ARBUSDT,TRUMPUSDT,BTCUSDT`.

## На PocketBook
1. Підключіть Wi-Fi, відкрийте **Браузер** → адресу сторінки → додайте в закладки.
2. Налаштування → Годинник (або Енергозбереження): *Вимикати через* — **Ніколи**,
   *Блокувати клавіатуру* — **Ніколи**.
3. Тримайте рідер на зарядці.

Сторінка сама перезавантажується кожні ~5 хв і бере свіжу версію (оновлюється на GitHub раз на 10 хв).
Годинник іде локально з часу рідера — виставте правильний час у налаштуваннях.

## Якщо графік не розпізнався
На екрані буде «не вдалося розпізнати графік». Сира сторінка обленерго зберігається
за адресою `…/debug/shutdowns.html` — надішліть її мені, підлаштую парсер (`outages.py`).
Також можливо, що сайт обленерго блокує запити з серверів GitHub (зарубіжні IP) —
тоді на екрані буде «сайт обленерго недоступний», і є запасний варіант через Telegram-канал.

## Локальний тест
```
pip install -r requirements.txt
MOCK=1 python build.py      # тестові дані → out/index.html
python build.py             # реальні дані
```
