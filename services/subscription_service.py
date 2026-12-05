from aiogram import Bot

from config import CHANNEL_ID

MEMBER_STATUSES = {"member", "administrator", "creator"}


async def is_subscribed(bot: Bot, user_id: int) -> bool:
               member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
               print(">>> ПОДПИСКА: user_id =", user_id, "| status =", member.status, "| CHANNEL_ID =", CHANNEL_ID)
               return str(getattr(member.status, "value", member.status)) in MEMBER_STATUSES