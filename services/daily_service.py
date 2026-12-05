from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from config import UTC_OFFSET
from database.database import session_factory
from database.models import DailyRun, DailySubscriber, DictionaryEntry
from utils.helpers import format_entries


def local_now() -> datetime:
    """Текущее время в часовом поясе из настройки UTC_OFFSET."""
    return datetime.now(timezone(timedelta(hours=UTC_OFFSET)))


async def word_for(day: date) -> list[DictionaryEntry]:
    """Слово дня для даты: идёт по кругу по словарю, пока не пройдут все слова.

    Возвращает все переводы выбранного русского слова (пустой список, если словарь пуст)."""
    async with session_factory() as session:
        entries = list(await session.scalars(select(DictionaryEntry).order_by(DictionaryEntry.id)))
    if not entries:
        return []

    groups: dict[str, list[DictionaryEntry]] = {}
    for entry in entries:
        groups.setdefault(entry.russian_norm, []).append(entry)
    keys = list(groups)
    return groups[keys[day.toordinal() % len(keys)]]


def daily_text(entries: list[DictionaryEntry]) -> str:
    return "🌅 <b>Слово дня</b>\n\n" + format_entries(entries)


async def is_enabled(telegram_id: int) -> bool:
    async with session_factory() as session:
        row = await session.scalar(
            select(DailySubscriber).where(DailySubscriber.telegram_id == telegram_id)
        )
        return row is not None


async def toggle(telegram_id: int) -> bool:
    """Включает или выключает рассылку. Возвращает новое состояние."""
    try:
        async with session_factory() as session:
            async with session.begin():
                row = await session.scalar(
                    select(DailySubscriber).where(DailySubscriber.telegram_id == telegram_id)
                )
                if row is not None:
                    await session.delete(row)
                    return False
                session.add(DailySubscriber(telegram_id=telegram_id))
                return True
    except IntegrityError:  # двойное нажатие: запись уже создана
        return True


async def subscriber_ids() -> list[int]:
    async with session_factory() as session:
        return list(await session.scalars(select(DailySubscriber.telegram_id)))


async def remove_subscriber(telegram_id: int):
    async with session_factory() as session:
        async with session.begin():
            await session.execute(
                delete(DailySubscriber).where(DailySubscriber.telegram_id == telegram_id)
            )


async def claim_day(day: str) -> bool:
    """Отмечает, что рассылка за день началась. False, если за этот день она уже была."""
    try:
        async with session_factory() as session:
            async with session.begin():
                session.add(DailyRun(day=day))
        return True
    except IntegrityError:
        return False


async def reset_day(day: str):
    """Стирает отметку за день (нужно, чтобы повторить тестовую рассылку)."""
    async with session_factory() as session:
        async with session.begin():
            await session.execute(delete(DailyRun).where(DailyRun.day == day))