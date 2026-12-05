from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

BTN_ADD = "➕ Добавить слово"
BTN_EDIT = "✏️ Изменить слово"
BTN_DELETE = "🗑 Удалить слово"
BTN_VIEW = "📋 Просмотреть словарь"
BTN_EXPORT = "📤 Выгрузить словарь в Excel"
BTN_IMPORT = "📥 Загрузить Excel (заменить словарь)"
BTN_STATS = "📊 Статистика"
BTN_TICKETS = "🆘 Обращения пользователей"
BTN_LOG = "📜 Журнал действий"
BTN_MAIN = "🔙 Главное меню"
BTN_CANCEL = "❌ Отмена"
BTN_SKIP = "⏭ Пропустить"


def admin_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_STATS)],
            [KeyboardButton(text=BTN_IMPORT)],
            [KeyboardButton(text=BTN_ADD), KeyboardButton(text=BTN_EDIT)],
            [KeyboardButton(text=BTN_DELETE), KeyboardButton(text=BTN_VIEW)],
            [KeyboardButton(text=BTN_EXPORT), KeyboardButton(text=BTN_TICKETS)],
            [KeyboardButton(text=BTN_LOG), KeyboardButton(text=BTN_MAIN)],
        ],
        resize_keyboard=True,
    )


def cancel_menu(with_skip: bool = False) -> ReplyKeyboardMarkup:
    row = [KeyboardButton(text=BTN_CANCEL)]
    if with_skip:
        row.insert(0, KeyboardButton(text=BTN_SKIP))
    return ReplyKeyboardMarkup(keyboard=[row], resize_keyboard=True)


def confirm_kb(prefix: str, confirm_text: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text=confirm_text, callback_data=f"{prefix}:yes"),
            InlineKeyboardButton(text="❌ Отменить", callback_data=f"{prefix}:no"),
        ]]
    )


def entries_kb(prefix: str, entries, icon: str) -> InlineKeyboardMarkup:
    """Список записей для выбора: по кнопке на каждую плюс «Отмена»."""
    rows = [
        [InlineKeyboardButton(text=f"{icon} {e.pontic}"[:60], callback_data=f"{prefix}:pick:{e.id}")]
        for e in entries
    ]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data=f"{prefix}:no")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def delete_confirm_kb(entry_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="🗑 Подтвердить удаление", callback_data=f"del:yes:{entry_id}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="del:no"),
        ]]
    )


def edit_fields_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Русское слово", callback_data="edf:russian"),
                InlineKeyboardButton(text="Понтийское слово", callback_data="edf:pontic"),
            ],
            [
                InlineKeyboardButton(text="Транскрипция", callback_data="edf:transcription"),
                InlineKeyboardButton(text="Примечание", callback_data="edf:note"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="edf:cancel")],
        ]
    )


def edit_more_kb(entry_id: int) -> InlineKeyboardMarkup:
    """После сохранения правки: изменить в этом слове что-то ещё или закончить."""
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="✏️ Изменить ещё", callback_data=f"edit:more:{entry_id}"),
            InlineKeyboardButton(text="✅ Готово", callback_data="edit:done"),
        ]]
    )


def view_start_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📚 Показать весь словарь", callback_data="dict:page:0")]]
    )


def pager_kb(page: int, pages: int) -> InlineKeyboardMarkup:
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"dict:page:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="dict:noop"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"dict:page:{page + 1}"))
    return InlineKeyboardMarkup(
        inline_keyboard=[nav, [InlineKeyboardButton(text="🔎 Новый поиск", callback_data="dict:search")]]
    )