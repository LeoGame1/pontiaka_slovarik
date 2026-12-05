from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from database.database import session_factory
from database.models import User, utcnow


async def touch_user(telegram_id: int, first_name: str, username: str | None):
    """Запоминает пользователя: создаёт запись или обновляет имя и время последнего визита."""
    try:
        async with session_factory() as session:
            async with session.begin():
                user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
                if user is None:
                    session.add(User(telegram_id=telegram_id, first_name=first_name, username=username))
                else:
                    user.first_name = first_name
                    user.username = username
                    user.last_seen_at = utcnow()
    except IntegrityError:
        pass  # два сообщения одновременно: вторая запись уже создана, ничего страшного