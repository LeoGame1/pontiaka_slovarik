import asyncio
from datetime import datetime
from types import SimpleNamespace

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMIN_IDS
from keyboard import admin as akb
from keyboard.user import BTN_ADMIN, main_menu
from services import admin_log, dictionary_service, excel_service, stats_service
from services.dictionary_service import DuplicateEntry
from states.admin_states import AddWordStates, DeleteWordStates, EditWordStates, ViewStates
from utils.helpers import check_pontic_text, clean_text, esc, format_entries, page_count

router = Router()
# Весь роутер доступен только админам и только в личке
router.message.filter(F.from_user.id.in_(ADMIN_IDS), F.chat.type == "private")
router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))

# Кнопки меню: их нельзя принимать за введённый текст
NAV = {
    akb.BTN_ADD, akb.BTN_EDIT, akb.BTN_DELETE, akb.BTN_VIEW, akb.BTN_EXPORT,
    akb.BTN_IMPORT, akb.BTN_STATS, akb.BTN_TICKETS, akb.BTN_LOG,
    akb.BTN_MAIN, akb.BTN_CANCEL, BTN_ADMIN,
}
PAGE_SIZE = 5
FIELD_TITLES = {
    "russian": "Русское слово",
    "pontic": "Понтийское слово",
    "transcription": "Транскрипция",
    "note": "Примечание",
}


async def edit_text_safe(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None):
    """Редактирует сообщение с кнопкой; «message is not modified» не считаем ошибкой."""
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise


async def remove_buttons(callback: CallbackQuery):
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except TelegramBadRequest:
        pass


async def back_to_panel(callback: CallbackQuery):
    await callback.message.answer("Выбери действие 👇", reply_markup=akb.admin_menu())


# ---------------------------------------------------------------- вход и навигация
@router.message(Command("admin"))
@router.message(F.text == BTN_ADMIN)
async def open_admin(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("⚙️ <b>Админ-панель</b>\nВыбери действие 👇", reply_markup=akb.admin_menu())


@router.message(F.text == akb.BTN_MAIN)
async def to_main_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Главное меню 👇", reply_markup=main_menu(is_admin=True))


@router.message(F.text == akb.BTN_CANCEL)
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=akb.admin_menu())


# ---------------------------------------------------------------- статистика и журнал
@router.message(F.text == akb.BTN_STATS)
async def show_stats(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    stats = await stats_service.collect(bot)
    await message.answer(stats_service.format_stats(stats))


@router.message(F.text == akb.BTN_LOG)
async def show_log(message: Message, state: FSMContext):
    await state.clear()
    actions = await admin_log.recent(20)
    if not actions:
        await message.answer("📜 Журнал пока пуст.")
        return

    text = "📜 <b>Журнал действий</b> (последние 20, время UTC)\n\n"
    for a in actions:
        title = admin_log.ACTION_TITLES.get(a.action, a.action)
        block = f"{a.created_at:%d.%m %H:%M} · <code>{a.admin_id}</code> · {title}\n"
        if a.details:
            block += f"{esc(a.details)}\n"
        block += "\n"
        if len(text) + len(block) > 3900:  # лимит Telegram — 4096 символов
            text += "…"
            break
        text += block
    await message.answer(text)


# ---------------------------------------------------------------- добавление слова
@router.message(F.text == akb.BTN_ADD)
async def add_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AddWordStates.russian)
    await message.answer("➕ Введи <b>русское слово</b>:", reply_markup=akb.cancel_menu())


@router.message(AddWordStates.russian, F.text, ~F.text.in_(NAV))
async def add_russian(message: Message, state: FSMContext):
    value = clean_text(message.text)
    if not value or len(value) > 255:
        await message.answer("Слово должно быть не пустым и не длиннее 255 символов.")
        return
    await state.update_data(russian=value)
    await state.set_state(AddWordStates.pontic)
    await message.answer("Теперь введи <b>понтийское слово</b> — греческими буквами:")


@router.message(AddWordStates.pontic, F.text, ~F.text.in_(NAV))
async def add_pontic(message: Message, state: FSMContext):
    value = clean_text(message.text)
    if not value or len(value) > 255:
        await message.answer("Слово должно быть не пустым и не длиннее 255 символов.")
        return

    data = await state.get_data()
    existing = await dictionary_service.find_pair(data["russian"], value)
    if existing:
        await message.answer(
            "⚠️ Такая запись уже есть в словаре:\n\n"
            + format_entries([existing])
            + "\n\nВведи другое понтийское слово или нажми «❌ Отмена»."
        )
        return

    await state.update_data(pontic=value)
    await state.set_state(AddWordStates.transcription)
    await message.answer("Введи <b>транскрипцию</b> — произношение русскими буквами:")


@router.message(AddWordStates.transcription, F.text, ~F.text.in_(NAV))
async def add_transcription(message: Message, state: FSMContext):
    value = clean_text(message.text)
    if not value or len(value) > 255:
        await message.answer("Транскрипция должна быть не пустой и не длиннее 255 символов.")
        return
    await state.update_data(transcription=value)
    await state.set_state(AddWordStates.note)
    await message.answer(
        "Введи <b>значение или примечание</b> (необязательно) либо нажми «⏭ Пропустить»:",
        reply_markup=akb.cancel_menu(with_skip=True),
    )


@router.message(AddWordStates.note, F.text, ~F.text.in_(NAV))
async def add_note(message: Message, state: FSMContext):
    raw = message.text.strip()
    note = "" if raw in {akb.BTN_SKIP, "-"} else clean_text(raw)
    await state.update_data(note=note)
    data = await state.get_data()

    # SimpleNamespace — «пустой объект» с полями: так предпросмотр рисуется
    # той же функцией format_entries, что и записи из базы
    preview = SimpleNamespace(
        russian=data["russian"],
        pontic=data["pontic"],
        transcription=data["transcription"],
        note=note,
    )
    text = "Проверь запись перед добавлением:\n\n" + format_entries([preview])

    bad = check_pontic_text(data["pontic"])
    if bad:
        chars = ", ".join(f"«{esc(c)}»" for c in bad[:6])
        text += (
            f"\n\n⚠️ <b>Предупреждение:</b> в понтийском слове есть не греческие символы: {chars}.\n"
            "Если это осознанно, запись всё равно можно добавить."
        )

    await state.set_state(AddWordStates.confirm)
    await message.answer(
        text,
        reply_markup=akb.confirm_kb("add", "⚠️ Добавить как есть" if bad else "✅ Добавить"),
    )


@router.callback_query(AddWordStates.confirm, F.data == "add:yes")
async def add_confirm(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    try:
        entry = await dictionary_service.add_entry(
            data["russian"], data["pontic"], data["transcription"], data.get("note", "")
        )
    except DuplicateEntry:
        await state.clear()
        await callback.answer("Такая запись уже существует.", show_alert=True)
        return

    await state.clear()
    await admin_log.log_action(callback.from_user.id, "dictionary_add", f"{entry.russian} / {entry.pontic}")
    await callback.answer("Добавлено")
    await edit_text_safe(callback, "✅ Слово добавлено в словарь:\n\n" + format_entries([entry]))
    await back_to_panel(callback)


@router.callback_query(AddWordStates.confirm, F.data == "add:no")
async def add_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer()
    await edit_text_safe(callback, "Добавление отменено.")
    await back_to_panel(callback)


# ---------------------------------------------------------------- изменение слова
@router.message(F.text == akb.BTN_EDIT)
async def edit_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(EditWordStates.ask_word)
    await message.answer(
        "✏️ Введи <b>русское слово</b>, которое нужно изменить:",
        reply_markup=akb.cancel_menu(),
    )


async def show_edit_fields(target: Message, state: FSMContext, entry):
    await state.set_state(EditWordStates.choose_field)
    await state.update_data(entry_id=entry.id)
    await target.answer(
        "Текущая запись:\n\n" + format_entries([entry]) + "\n\nЧто изменить?",
        reply_markup=akb.edit_fields_kb(),
    )


@router.message(EditWordStates.ask_word, F.text, ~F.text.in_(NAV))
async def edit_find(message: Message, state: FSMContext):
    entries = await dictionary_service.search(message.text)
    if not entries:
        await message.answer("Такого слова нет в словаре. Проверь написание и введи ещё раз.")
        return
    if len(entries) == 1:
        await show_edit_fields(message, state, entries[0])
        return
    await message.answer(
        f"Найдено записей: {len(entries)}. Выбери, какую изменить:\n\n" + format_entries(entries),
        reply_markup=akb.entries_kb("edsel", entries, "✏️"),
    )


@router.callback_query(F.data.startswith("edsel:pick:"))
async def edit_pick(callback: CallbackQuery, state: FSMContext):
    entry = await dictionary_service.get_entry(int(callback.data.split(":")[2]))
    if entry is None:
        await callback.answer("Запись не найдена.", show_alert=True)
        return
    await callback.answer()
    await show_edit_fields(callback.message, state, entry)


@router.callback_query(F.data == "edsel:no")
async def edit_pick_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer()
    await edit_text_safe(callback, "Изменение отменено.")
    await back_to_panel(callback)


@router.callback_query(EditWordStates.choose_field, F.data.startswith("edf:"))
async def edit_choose_field(callback: CallbackQuery, state: FSMContext):
    field = callback.data.split(":")[1]
    if field == "cancel":
        await state.clear()
        await callback.answer()
        await edit_text_safe(callback, "Изменение отменено.")
        await back_to_panel(callback)
        return
    if field not in FIELD_TITLES:
        await callback.answer()
        return

    await state.update_data(field=field)
    await state.set_state(EditWordStates.new_value)
    await callback.answer()
    hint = " Отправь «-», чтобы очистить примечание." if field == "note" else ""
    await callback.message.answer(
        f"Введи новое значение для поля «{FIELD_TITLES[field]}».{hint}",
        reply_markup=akb.cancel_menu(),
    )


@router.message(EditWordStates.new_value, F.text, ~F.text.in_(NAV))
async def edit_new_value(message: Message, state: FSMContext):
    data = await state.get_data()
    field, entry_id = data["field"], data["entry_id"]
    value = clean_text(message.text)
    if field == "note" and value == "-":
        value = ""
    if field != "note" and (not value or len(value) > 255):
        await message.answer("Значение должно быть не пустым и не длиннее 255 символов.")
        return

    entry = await dictionary_service.get_entry(entry_id)
    if entry is None:
        await state.clear()
        await message.answer("Запись больше не существует.", reply_markup=akb.admin_menu())
        return

    new = SimpleNamespace(
        russian=entry.russian, pontic=entry.pontic,
        transcription=entry.transcription, note=entry.note,
    )
    setattr(new, field, (value or None) if field == "note" else value)

    if field in {"russian", "pontic"}:
        clash = await dictionary_service.find_pair(new.russian, new.pontic)
        if clash is not None and clash.id != entry.id:
            await message.answer("⚠️ Такая пара уже есть в словаре. Введи другое значение.")
            return

    bad = check_pontic_text(value) if field == "pontic" else []
    old_value = getattr(entry, field) or "—"
    text = (
        "Итоговый вариант записи:\n\n" + format_entries([new])
        + f"\n\nИзменяется поле «{FIELD_TITLES[field]}»: <i>{esc(old_value)}</i> → <i>{esc(value or '—')}</i>"
    )
    if bad:
        chars = ", ".join(f"«{esc(c)}»" for c in bad[:6])
        text += f"\n\n⚠️ <b>Предупреждение:</b> в понтийском слове есть не греческие символы: {chars}."

    await state.update_data(new_value=value)
    await state.set_state(EditWordStates.confirm)
    await message.answer(
        text,
        reply_markup=akb.confirm_kb("edit", "⚠️ Сохранить как есть" if bad else "✅ Сохранить"),
    )


@router.callback_query(EditWordStates.confirm, F.data == "edit:yes")
async def edit_confirm(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    try:
        entry = await dictionary_service.update_entry(data["entry_id"], data["field"], data.get("new_value", ""))
    except DuplicateEntry:
        await state.clear()
        await callback.answer("Такая пара уже существует. Изменение не сохранено.", show_alert=True)
        await back_to_panel(callback)
        return
    await state.clear()
    if entry is None:
        await callback.answer("Запись не найдена.", show_alert=True)
        await back_to_panel(callback)
        return

    await admin_log.log_action(
        callback.from_user.id,
        "dictionary_edit",
        f"{entry.russian} / {entry.pontic}: поле «{FIELD_TITLES[data['field']]}» → {data.get('new_value') or '—'}",
    )
    await callback.answer("Сохранено")
    await edit_text_safe(
        callback,
        "✅ Запись обновлена:\n\n" + format_entries([entry])
        + "\n\nХочешь изменить в этом слове что-то ещё?",
        akb.edit_more_kb(entry.id),
    )


@router.callback_query(EditWordStates.confirm, F.data == "edit:no")
async def edit_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer()
    await edit_text_safe(callback, "Изменение отменено.")
    await back_to_panel(callback)


@router.callback_query(F.data.startswith("edit:more:"))
async def edit_more(callback: CallbackQuery, state: FSMContext):
    entry = await dictionary_service.get_entry(int(callback.data.split(":")[2]))
    if entry is None:
        await callback.answer("Запись не найдена.", show_alert=True)
        return
    await callback.answer()
    await remove_buttons(callback)
    await show_edit_fields(callback.message, state, entry)


@router.callback_query(F.data == "edit:done")
async def edit_done(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer()
    await remove_buttons(callback)
    await back_to_panel(callback)


# ---------------------------------------------------------------- удаление слова
@router.message(F.text == akb.BTN_DELETE)
async def delete_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(DeleteWordStates.ask_word)
    await message.answer(
        "🗑 Введи <b>русское слово</b>, которое нужно удалить:",
        reply_markup=akb.cancel_menu(),
    )


@router.message(DeleteWordStates.ask_word, F.text, ~F.text.in_(NAV))
async def delete_find(message: Message):
    entries = await dictionary_service.search(message.text)
    if not entries:
        await message.answer("Такого слова нет в словаре. Проверь написание и введи ещё раз.")
        return
    await message.answer(
        f"Найдено записей: {len(entries)}. Выбери, какую удалить:\n\n" + format_entries(entries),
        reply_markup=akb.entries_kb("del", entries, "🗑"),
    )


@router.callback_query(F.data.startswith("del:pick:"))
async def delete_pick(callback: CallbackQuery):
    entry = await dictionary_service.get_entry(int(callback.data.split(":")[2]))
    if entry is None:
        await callback.answer("Запись не найдена.", show_alert=True)
        return
    await callback.answer()
    await callback.message.answer(
        "Удалить эту запись?\n\n" + format_entries([entry]),
        reply_markup=akb.delete_confirm_kb(entry.id),
    )


@router.callback_query(F.data.startswith("del:yes:"))
async def delete_confirm(callback: CallbackQuery, state: FSMContext):
    entry = await dictionary_service.delete_entry(int(callback.data.split(":")[2]))
    await state.clear()
    if entry is None:
        await callback.answer("Запись уже удалена.", show_alert=True)
        return
    await admin_log.log_action(callback.from_user.id, "dictionary_delete", f"{entry.russian} / {entry.pontic}")
    await callback.answer("Удалено")
    await edit_text_safe(callback, f"🗑 Запись удалена: «{esc(entry.russian)}» — «{esc(entry.pontic)}».")
    await back_to_panel(callback)


@router.callback_query(F.data == "del:no")
async def delete_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer()
    await edit_text_safe(callback, "Удаление отменено.")
    await back_to_panel(callback)


# ---------------------------------------------------------------- выгрузка в Excel
@router.message(F.text == akb.BTN_EXPORT)
async def export_dictionary(message: Message, state: FSMContext):
    await state.clear()
    entries = await dictionary_service.all_rows()
    data = await asyncio.to_thread(excel_service.build_workbook, entries)
    filename = f"pontic_dictionary_{datetime.now():%Y%m%d_%H%M}.xlsx"
    caption = (
        f"📤 Словарь выгружен. Слов: {len(entries)}."
        if entries else "Словарь пока пуст: в файле только заголовки."
    )
    await message.answer_document(BufferedInputFile(data, filename=filename), caption=caption)
    await admin_log.log_action(message.from_user.id, "dictionary_export", f"слов: {len(entries)}")


# ---------------------------------------------------------------- просмотр словаря
async def render_page(state: FSMContext, page_number: int):
    query = (await state.get_data()).get("view_query")
    items, total = await dictionary_service.page(query, page_number, PAGE_SIZE)
    pages = page_count(total, PAGE_SIZE)
    if total and not items:  # страница вышла за границы (например, после удаления записей)
        page_number = pages - 1
        items, total = await dictionary_service.page(query, page_number, PAGE_SIZE)

    if not total:
        text = f"По запросу «{esc(query)}» ничего не найдено." if query else "Словарь пока пуст."
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🔎 Новый поиск", callback_data="dict:search")]]
        )
        return text, kb

    head = "📋 <b>Словарь</b>"
    if query:
        head += f" · поиск «{esc(query)}»"
    head += f"\nНайдено: {total}\n\n"
    return head + format_entries(items), akb.pager_kb(page_number, pages)


@router.message(F.text == akb.BTN_VIEW)
async def view_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ViewStates.ask_query)
    await state.update_data(view_query=None)
    await message.answer(
        "📋 Введи русское слово (или его часть) для поиска или открой весь словарь:",
        reply_markup=akb.view_start_kb(),
    )


@router.message(StateFilter(ViewStates.ask_query, ViewStates.browsing), F.text, ~F.text.in_(NAV))
async def view_search(message: Message, state: FSMContext):
    await state.update_data(view_query=clean_text(message.text)[:100])
    await state.set_state(ViewStates.browsing)
    text, kb = await render_page(state, 0)
    await message.answer(text, reply_markup=kb)


@router.callback_query(StateFilter(ViewStates.ask_query, ViewStates.browsing), F.data.startswith("dict:page:"))
async def view_page(callback: CallbackQuery, state: FSMContext):
    page_number = int(callback.data.split(":")[2])
    if await state.get_state() == ViewStates.ask_query.state:
        await state.update_data(view_query=None)  # «Показать весь словарь»
    await state.set_state(ViewStates.browsing)
    text, kb = await render_page(state, page_number)
    await callback.answer()
    await edit_text_safe(callback, text, kb)


@router.callback_query(F.data == "dict:search")
async def view_new_search(callback: CallbackQuery, state: FSMContext):
    await state.set_state(ViewStates.ask_query)
    await state.update_data(view_query=None)
    await callback.answer()
    await callback.message.answer("Введи русское слово (или его часть) для поиска:")


@router.callback_query(F.data == "dict:noop")
async def noop(callback: CallbackQuery):
    await callback.answer()