import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from services import admin_log, ticket_service

from config import ADMIN_IDS
from keyboard import admin as akb
from keyboard.support import STATUS_TITLES
from services import ticket_service
from utils.helpers import esc, page_count

router = Router()
router.message.filter(F.from_user.id.in_(ADMIN_IDS), F.chat.type == "private")
router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))

PAGE_SIZE = 8
STATUS_EMOJI = {"open": "🟢", "in_progress": "🟡", "closed": "✅"}


async def edit_safe(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None):
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise


def filters_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🟢 Открытые", callback_data="tkl:open:0"),
                InlineKeyboardButton(text="🟡 В работе", callback_data="tkl:in_progress:0"),
            ],
            [
                InlineKeyboardButton(text="✅ Закрытые", callback_data="tkl:closed:0"),
                InlineKeyboardButton(text="📋 Все", callback_data="tkl:all:0"),
            ],
        ]
    )


def list_kb(tickets, status: str, page: int, pages: int) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=f"{STATUS_EMOJI.get(t.status, '')} #{t.id} · {t.first_name or t.user_id}"[:60],
            callback_data=f"tkv:{t.id}:{status}:{page}",
        )]
        for t in tickets
    ]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"tkl:{status}:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="tkn"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"tkl:{status}:{page + 1}"))
    rows.append(nav)
    rows.append([InlineKeyboardButton(text="🔙 К фильтрам", callback_data="tkl:menu:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def view_kb(ticket_id: int, status: str, page: int) -> InlineKeyboardMarkup:
    def button(title: str, new_status: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(
            text=title, callback_data=f"tkp:{ticket_id}:{new_status}:{status}:{page}"
        )

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [button("⏳ В работе", "in_progress"), button("✅ Закрыть", "closed"), button("🔄 Открыть", "open")],
            [InlineKeyboardButton(text="🔙 К списку", callback_data=f"tkl:{status}:{page}")],
        ]
    )


def format_ticket(ticket, messages) -> str:
    username = f"@{esc(ticket.username)}" if ticket.username else "—"
    head = (
        f"🆘 <b>Тикет #{ticket.id}</b> — {STATUS_TITLES.get(ticket.status, ticket.status)}\n"
        f"Создан: {ticket.created_at:%d.%m.%Y %H:%M} UTC\n\n"
        f"Пользователь: {esc(ticket.first_name) or '—'}\n"
        f"Username: {username}\n"
        f"Telegram ID: <code>{ticket.user_id}</code>\n\n"
        "<b>История:</b>\n"
    )
    lines = []
    for m in messages:
        who = "👤 Пользователь" if m.sender == "user" else "🛡 Админ"
        lines.append(f"{who} · {m.created_at:%d.%m %H:%M}\n{esc(m.text)}")
    body = "\n\n".join(lines)
    room = 3800 - len(head)  # лимит Telegram — 4096 символов на сообщение
    if len(body) > room:
        body = "…\n" + body[-(room - 2):]
    return head + body


async def render_ticket(callback: CallbackQuery, ticket_id: int, status: str, page: int):
    ticket, messages = await ticket_service.get_ticket_with_messages(ticket_id)
    if ticket is None:
        await callback.answer("Тикет не найден.", show_alert=True)
        return
    await edit_safe(callback, format_ticket(ticket, messages), view_kb(ticket_id, status, page))


@router.message(F.text == akb.BTN_TICKETS)
async def tickets_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🆘 <b>Обращения пользователей</b>\n"
        "Выбери фильтр. Отвечать на обращения нужно через Reply в группе поддержки.",
        reply_markup=filters_kb(),
    )


@router.callback_query(F.data.startswith("tkl:"))
async def tickets_list(callback: CallbackQuery):
    _, status, page_raw = callback.data.split(":")
    await callback.answer()
    if status == "menu":
        await edit_safe(
            callback,
            "🆘 <b>Обращения пользователей</b>\nВыбери фильтр.",
            filters_kb(),
        )
        return

    page = int(page_raw)
    filter_status = None if status == "all" else status
    tickets, total = await ticket_service.list_tickets(filter_status, page, PAGE_SIZE)
    pages = page_count(total, PAGE_SIZE)
    if total and not tickets:  # страница вышла за границы
        page = pages - 1
        tickets, total = await ticket_service.list_tickets(filter_status, page, PAGE_SIZE)

    title = "Все обращения" if filter_status is None else f"Обращения: {STATUS_TITLES[filter_status]}"
    text = f"{title}\n\nОбращений нет." if not total else f"{title} · всего {total}\nВыбери тикет:"
    await edit_safe(callback, text, list_kb(tickets, status, page, pages))


@router.callback_query(F.data.startswith("tkv:"))
async def ticket_view(callback: CallbackQuery):
    _, ticket_id, status, page = callback.data.split(":")
    await callback.answer()
    await render_ticket(callback, int(ticket_id), status, int(page))


@router.callback_query(F.data.startswith("tkp:"))
async def ticket_change_status(callback: CallbackQuery, bot: Bot):
    _, ticket_id_raw, new_status, list_status, page = callback.data.split(":")
    ticket_id = int(ticket_id_raw)
    if new_status not in STATUS_TITLES:
        await callback.answer()
        return

    ticket, changed = await ticket_service.set_status(ticket_id, new_status)
    if ticket is None:
        await callback.answer("Тикет не найден.", show_alert=True)
        return
    if not changed:
        await callback.answer("Этот статус уже установлен.")
        return

    await callback.answer(f"Статус: {STATUS_TITLES[new_status]}")
    await admin_log.log_action(
        callback.from_user.id, "ticket_status", f"тикет #{ticket_id} → {STATUS_TITLES[new_status]}"
    )
    if new_status == "closed":
        try:
            await bot.send_message(
                ticket.user_id,
                f"✅ Твоё обращение #{ticket_id} закрыто. "
                "Если останутся вопросы — напиши в поддержку снова.",
            )
        except TelegramAPIError:
            logging.warning("Не удалось уведомить пользователя о закрытии тикета #%s", ticket_id)
    await render_ticket(callback, ticket_id, list_status, int(page))


@router.callback_query(F.data == "tkn")
async def noop(callback: CallbackQuery):
    await callback.answer()