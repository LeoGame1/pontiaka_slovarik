import logging

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message

from services import user_service


class TrackingMiddleware(BaseMiddleware):
    def __init__(self):
        self._seen: set[int] = set()

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")

        # считаем только личные чаты (участников группы админов не считаем)
        chat = None
        if isinstance(event, Message):
            chat = event.chat
        elif isinstance(event, CallbackQuery) and event.message is not None:
            chat = event.message.chat

        if (
            user is not None
            and not user.is_bot
            and user.id not in self._seen
            and (chat is None or chat.type == "private")
        ):
            try:
                await user_service.touch_user(user.id, user.first_name or "", user.username)
                self._seen.add(user.id)
            except Exception:
                logging.exception("Не удалось сохранить пользователя %s", user.id)

        return await handler(event, data)