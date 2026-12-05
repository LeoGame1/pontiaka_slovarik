import os

from dotenv import load_dotenv

load_dotenv(override=True)  # значения из .env важнее переменных окружения

BOT_TOKEN = os.getenv("BOT_TOKEN")
_channel_raw = os.getenv("CHANNEL_ID")
CHANNEL_URL = os.getenv("CHANNEL_URL")
_group_raw = os.getenv("SUPPORT_GROUP_ID")
_admins_raw = os.getenv("ADMIN_IDS", "")
_daily_time = os.getenv("DAILY_WORD_TIME", "09:00").strip()
_utc_offset = os.getenv("UTC_OFFSET", "3").strip()

if not BOT_TOKEN:
    raise SystemExit("Не задан BOT_TOKEN. Проверь файл .env")

if not _channel_raw or not CHANNEL_URL:
    raise SystemExit("Не заданы CHANNEL_ID и CHANNEL_URL. Проверь файл .env")

if not _group_raw or not _group_raw.lstrip("-").isdigit():
    raise SystemExit("Не задан SUPPORT_GROUP_ID (число вида -100...). Проверь файл .env")

# Числовой ID канала превращаем в число, @имя оставляем текстом
CHANNEL_ID: int | str = (
    int(_channel_raw) if _channel_raw.lstrip("-").isdigit() else _channel_raw
)
SUPPORT_GROUP_ID = int(_group_raw)

# ID админов: "123, 456" -> {123, 456}
ADMIN_IDS = {
    int(x) for x in _admins_raw.replace(";", ",").split(",") if x.strip().isdigit()
}
if not ADMIN_IDS:
    raise SystemExit("Не задан ADMIN_IDS (Telegram ID админов через запятую). Проверь файл .env")

# Время рассылки «Слова дня»: "09:00" -> 9 часов 0 минут
try:
    _hour, _minute = (int(part) for part in _daily_time.split(":"))
    if not (0 <= _hour <= 23 and 0 <= _minute <= 59):
        raise ValueError
    DAILY_HOUR, DAILY_MINUTE = _hour, _minute
except ValueError:
    raise SystemExit("DAILY_WORD_TIME должно быть в формате ЧЧ:ММ, например 09:00")

try:
    UTC_OFFSET = int(_utc_offset)
except ValueError:
    raise SystemExit("UTC_OFFSET должно быть целым числом, например 3")

# Адрес веб-сервера мини-приложения (нужен, только если ты подключал webserver.py)
WEB_HOST = os.getenv("WEB_HOST", "127.0.0.1").strip()
try:
    WEB_PORT = int(os.getenv("WEB_PORT", "8080"))
except ValueError:
    raise SystemExit("WEB_PORT должно быть числом, например 8080")