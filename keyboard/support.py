from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

STATUS_TITLES = {"open": "Открыт", "in_progress": "В работе", "closed": "Закрыт"}


def ticket_status_kb(ticket_id: int) -> InlineKeyboardMarkup:
    """Кнопки под сообщением тикета в группе админов."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⏳ В работе", callback_data=f"tks:{ticket_id}:in_progress"),
                InlineKeyboardButton(text="✅ Закрыть", callback_data=f"tks:{ticket_id}:closed"),
                InlineKeyboardButton(text="🔄 Открыть", callback_data=f"tks:{ticket_id}:open"),
            ]
        ]
    )


def user_ticket_kb(ticket_id: int) -> InlineKeyboardMarkup:
    """Кнопки под ответом админа, их видит пользователь."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✍️ Ответить", callback_data=f"support:reply:{ticket_id}"),
                InlineKeyboardButton(text="✅ Закрыть обращение", callback_data=f"support:close:{ticket_id}"),
            ]
        ]
    )