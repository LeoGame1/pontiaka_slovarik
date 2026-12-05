import logging
from dataclasses import dataclass
from datetime import timedelta

from services import dictionary_service, excel_service, stats_service
from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy import func, select

from config import CHANNEL_ID
from database.database import session_factory
from database.models import DictionaryEntry, Ticket, User, utcnow


@dataclass
class Stats:
    users_total: int
    users_day: int
    users_month: int
    words: int
    tickets_total: int
    tickets_open: int
    tickets_in_progress: int
    channel_members: int | None


async def _count(session, model, *conditions) -> int:
    stmt = select(func.count()).select_from(model)
    for condition in conditions:
        stmt = stmt.where(condition)
    return int(await session.scalar(stmt) or 0)


async def collect(bot: Bot) -> Stats:
    now = utcnow()
    async with session_factory() as session:
        data = dict(
            users_total=await _count(session, User),
            users_day=await _count(session, User, User.created_at >= now - timedelta(days=1)),
            users_month=await _count(session, User, User.created_at >= now - timedelta(days=30)),
            words=await _count(session, DictionaryEntry),
            tickets_total=await _count(session, Ticket),
            tickets_open=await _count(session, Ticket, Ticket.status == "open"),
            tickets_in_progress=await _count(session, Ticket, Ticket.status == "in_progress"),
        )

    # Число подписчиков канала знает только Telegram; если запрос не удался, покажем «недоступно»
    try:
        channel_members = await bot.get_chat_member_count(CHANNEL_ID)
    except TelegramAPIError:
        logging.warning("Не удалось получить число подписчиков канала")
        channel_members = None
    return Stats(channel_members=channel_members, **data)


def format_stats(s: Stats) -> str:
    channel = "недоступно" if s.channel_members is None else str(s.channel_members)
    return (
        "📊 <b>Статистика</b>\n\n"
        f"👥 Пользователей бота: <b>{s.users_total}</b>\n"
        f"🆕 Новых за 24 часа: <b>{s.users_day}</b>\n"
        f"🆕 Новых за 30 дней: <b>{s.users_month}</b>\n"
        f"📢 Подписчиков канала (данные Telegram): <b>{channel}</b>\n"
        f"📖 Слов в словаре: <b>{s.words}</b>\n"
        f"🆘 Обращений всего: <b>{s.tickets_total}</b>\n"
        f"🟢 Открытых тикетов: <b>{s.tickets_open}</b>, в работе: <b>{s.tickets_in_progress}</b>"
    )