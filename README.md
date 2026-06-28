# RF Apartment Bot

Telegram-бот для мониторинга квартир на flip в Москве: парсинг Циан и Avito, оценка по компам и формуле MFI (Flip Index), три режима поиска.

## Возможности

- Фоновый сбор объявлений с **Циан** (основная машина) и **Avito** (локально или через агент на втором ПК без VPN)
- Фильтры: внутри МКАД, от 44 м², метро ≤12 мин, лифт, электроплита, не 1 этаж
- Три режима flip: **Макс. профит**, **Объединённые**, **От 95 м² до 38M**
- Оценка сделки: компы, MFI, правило 70%, P/L с издержками
- Telegram: просмотр топ-N по запросу (без авто-спама по умолчанию)

## Архитектура

```
Основной ПК          Домашний сервер (опционально)
├─ Telegram bot      └─ Avito agent → POST hub:8787
├─ Scan worker (Cian)
└─ Hub ingest API
```

## Быстрый старт

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium

cp .env.example .env
# Заполните BOT_TOKEN, HUB_SECRET

# Вход в Циан и Avito (один раз, с экраном)
./login.sh cian
./login.sh avito

# Локальный запуск
./run_hub.sh          # hub API
python -m bot.scan_worker
python -m bot.main    # Telegram
```

Systemd-сервисы: `./install_services.sh`

## Переменные окружения

См. `.env.example`. Секреты и профили браузера **не коммитятся**.

| Переменная | Описание |
|------------|----------|
| `BOT_TOKEN` | Токен Telegram-бота |
| `RUN_MODE` | `hub` / `avito_agent` |
| `HUB_URL` | URL hub на основной машине (для агента) |
| `AUTO_NOTIFY` | `0` — только по запросу, `1` — авто-рассылка |

## Avito без VPN

Avito часто блокирует VPN. Вариант: второй ПК в домашней сети без VPN, `RUN_MODE=avito_agent`, данные шлёт на hub:

```bash
HOME_HOST=user@server HUB_IP=100.x.x.x HUB_SECRET=... ./deploy_home_agent.sh
```

## Структура

```
bot/
  providers/     # cian.py, avito.py
  analysis/      # market, comps, flip_formula, scoring
  main.py        # Telegram
  scan_worker.py # фоновый скан
  agent.py       # Avito-агент
scripts/         # утилиты и пробы
```

## Disclaimer

Парсинг может противоречить правилам площадок. Используйте на свой риск. Оценки — ориентир, не инвестиционная рекомендация.
