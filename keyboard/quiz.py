from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def question_kb(pos: int, options: list[dict]) -> InlineKeyboardMarkup:
    """Одна кнопка на вариант ответа. В кнопке: номер вопроса и номер варианта."""
    rows = [
        [InlineKeyboardButton(text=option["pontic"][:60], callback_data=f"qz:{pos}:{i}")]
        for i, option in enumerate(options)
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def again_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔄 Ещё раз", callback_data="qz:again")]]
    )