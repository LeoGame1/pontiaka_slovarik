from aiogram import BaseMiddleware, Bot
from aiogram.types import CallbackQuery, Message

from config import ADMIN_IDS, CHANNEL_URL
from keyboard.user import CB_CHECK_SUB, subscribe_kb
from services import subscription_service

NOT_SUBSCRIBED_TEXT = (
    "Ты ещё не подписался на наш канал. Подпишись, чтобы получить доступ к словарику"
)


class SubscriptionMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)

        # Админов не проверяем, чтобы не заблокировать самого себя
        if user.id in ADMIN_IDS:
            return await handler(event, data)

        # Группы (например, группа админов) не проверяем, только личные чаты
        chat = None
        if isinstance(event, Message):
            chat = event.chat
        elif isinstance(event, CallbackQuery) and event.message is not None:
            chat = event.message.chat
        if chat is not None and chat.type != "private":
            return await handler(event, data)

        # /start и кнопка «Я подписался» проверяют подписку сами
        if isinstance(event, Message) and (event.text or "").startswith("/start"):
            return await handler(event, data)
        if isinstance(event, CallbackQuery) and event.data == CB_CHECK_SUB:
            return await handler(event, data)

        bot: Bot = data["bot"]
        if await subscription_service.is_subscribed(bot, user.id):
            return await handler(event, data)

        # не подписан: сбрасываем состояние и просим подписаться
        state = data.get("state")
        if state is not None:
            await state.clear()

        if isinstance(event, CallbackQuery):
            await event.answer(NOT_SUBSCRIBED_TEXT, show_alert=True)
        elif isinstance(event, Message):
            await event.answer(NOT_SUBSCRIBED_TEXT, reply_markup=subscribe_kb(CHANNEL_URL))