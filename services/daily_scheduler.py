import asyncio
import logging
from datetime import timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter

from config import ADMIN_IDS, DAILY_HOUR, DAILY_MINUTE, UTC_OFFSET
from services import daily_service, subscription_service

CATCH_UP_HOURS = 3  # сколько часов после назначенного времени ещё можно отправить с опозданием


async def _send(bot: Bot, user_id: int, text: str):
    try:
        await bot.send_message(user_id, text)
    except TelegramRetryAfter as exc:  # Telegram просит притормозить
        await asyncio.sleep(exc.retry_after)
        await bot.send_message(user_id, text)


async def broadcast(bot: Bot, text: str):
    ids = await daily_service.subscriber_ids()
    sent = skipped = 0
    for user_id in ids:
        try:
            # Рассылка только тем, кто подписан на канал (админов не проверяем)
            if user_id not in ADMIN_IDS and not await subscription_service.is_subscribed(bot, user_id):
                skipped += 1
                continue
            await _send(bot, user_id, text)
            sent += 1
        except TelegramForbiddenError:
            await daily_service.remove_subscriber(user_id)  # заблокировал бота
        except TelegramAPIError:
            logging.warning("Слово дня: не удалось отправить пользователю %s", user_id, exc_info=True)
        await asyncio.sleep(0.05)  # лимит Telegram — около 30 сообщений в секунду
    logging.info("Слово дня: отправлено %s, пропущено (нет подписки на канал) %s", sent, skipped)


async def _tick(bot: Bot):
    now = daily_service.local_now()
    start = now.replace(hour=DAILY_HOUR, minute=DAILY_MINUTE, second=0, microsecond=0)
    if not (start <= now <= start + timedelta(hours=CATCH_UP_HOURS)):
        return

    entries = await daily_service.word_for(now.date())
    if not entries:
        return
    if not await daily_service.claim_day(now.date().isoformat()):
        return  # за сегодня уже отправляли
    await broadcast(bot, daily_service.daily_text(entries))


async def run(bot: Bot):
    logging.info("Слово дня: рассылка в %02d:%02d (UTC%+d)", DAILY_HOUR, DAILY_MINUTE, UTC_OFFSET)
    while True:
        try:
            await _tick(bot)
        except Exception:
            logging.exception("Ошибка рассылки слова дня")
        await asyncio.sleep(60)