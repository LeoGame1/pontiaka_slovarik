from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

BTN_TRANSLATOR = "📖 Переводчик"
BTN_DAILY = "🔔 Слово дня"
BTN_SUPPORT = "🆘 Техническая поддержка"
BTN_ABOUT = "ℹ️ О боте"
BTN_BACK = "🔙 Назад в меню"
BTN_ADMIN = "⚙️ Админ-панель"

MENU_BUTTONS = {BTN_TRANSLATOR, BTN_DAILY, BTN_SUPPORT, BTN_ABOUT, BTN_BACK, BTN_ADMIN}

CB_CHECK_SUB = "sub:check"


def main_menu(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BTN_TRANSLATOR), KeyboardButton(text=BTN_DAILY)],
        [KeyboardButton(text=BTN_SUPPORT), KeyboardButton(text=BTN_ABOUT)],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=BTN_ADMIN)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def back_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_BACK)]],
        resize_keyboard=True,
    )


def subscribe_kb(channel_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Подписаться на канал", url=channel_url)],
            [InlineKeyboardButton(text="✅ Я подписался", callback_data=CB_CHECK_SUB)],
        ]
    )


def suggestions_kb(entries) -> InlineKeyboardMarkup:
    """Кнопки-подсказки на случай опечатки в запросе."""
    rows = [
        [InlineKeyboardButton(text=f"👉 {e.russian}"[:60], callback_data=f"sug:{e.id}")]
        for e in entries
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def daily_kb(enabled: bool) -> InlineKeyboardMarkup:
    text = "🔕 Отключить рассылку" if enabled else "🔔 Присылать слово дня каждый день"
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=text, callback_data="daily:toggle")]]
    )