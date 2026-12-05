import asyncio
import logging
import time
import uuid
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import ADMIN_IDS
from keyboard import admin as akb
from services import admin_log, dictionary_service, excel_service
from services.dictionary_service import BusyError
from services.excel_service import ExcelError
from states.admin_states import ImportStates
from utils.helpers import esc

router = Router()
router.message.filter(F.from_user.id.in_(ADMIN_IDS), F.chat.type == "private")
router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))

UPLOAD_DIR = Path(__file__).resolve().parent.parent / "data" / "uploads"
MAX_FILE_MB = 10

NAV = {
    akb.BTN_ADD, akb.BTN_EDIT, akb.BTN_DELETE, akb.BTN_VIEW, akb.BTN_EXPORT,
    akb.BTN_IMPORT, akb.BTN_STATS, akb.BTN_TICKETS, akb.BTN_LOG, akb.BTN_MAIN, akb.BTN_CANCEL,
}


def cleanup_old_files():
    """Удаляет временные файлы старше суток (остаются, если загрузку бросили на полпути)."""
    if not UPLOAD_DIR.exists():
        return
    limit = time.time() - 24 * 3600
    for path in UPLOAD_DIR.iterdir():
        if path.is_file() and path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)


async def edit_safe(callback: CallbackQuery, text: str, markup=None):
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise


async def drop_file(state: FSMContext):
    data = await state.get_data()
    if data.get("import_path"):
        Path(data["import_path"]).unlink(missing_ok=True)


def bullets(items, limit: int) -> str:
    shown = "\n".join(f"• {esc(i)}" for i in items[:limit])
    more = f"\n…и ещё {len(items) - limit}" if len(items) > limit else ""
    return shown + more


def build_summary(parsed, diff) -> str:
    text = (
        "Файл успешно проверен.\n\n"
        f"Слов в новом файле: <b>{diff.total}</b>\n"
        f"Новых слов: <b>{diff.added}</b>\n"
        f"Изменённых слов: <b>{diff.updated}</b>\n"
        f"Удаляемых старых слов: <b>{diff.deleted}</b>\n"
    )
    if parsed.removed:
        text += f"\n♻️ <b>Повторы в файле удалены автоматически ({len(parsed.removed)}):</b>\n{bullets(parsed.removed, 4)}\n"
    if diff.old_total >= 10 and diff.deleted > diff.old_total / 2:
        text += "\n🚨 <b>Будет удалено больше половины текущих слов!</b> Убедись, что загружен нужный файл.\n"
    if parsed.warnings:
        text += f"\n⚠️ <b>Предупреждения ({len(parsed.warnings)}):</b>\n{bullets(parsed.warnings, 6)}\n"
    if parsed.notes:
        text += "\nℹ️ " + "\nℹ️ ".join(esc(n) for n in parsed.notes) + "\n"
    text += "\nПеред заменой автоматически создастся резервная копия.\nТы действительно хочешь полностью заменить текущий словарь?"
    return text


@router.message(Command("template"))
async def send_template(message: Message):
    data = await asyncio.to_thread(excel_service.build_template)
    await message.answer_document(
        BufferedInputFile(data, filename="pontic_dictionary_template.xlsx"),
        caption="Пустой шаблон для загрузки словаря.",
    )


@router.message(Command("duplicates"))
async def check_duplicates(message: Message, state: FSMContext):
    """Ищет повторы среди слов, которые уже лежат в словаре."""
    await drop_file(state)
    await state.clear()
    report = await dictionary_service.find_duplicates()
    exact, loose = report["exact"], report["loose"]
    if not exact and not loose:
        await message.answer("✅ Повторов в словаре не найдено.")
        return

    def line(a, b) -> str:
        return (f"• «{esc(a.russian)}»: «{esc(a.pontic)}» (ID {a.id}) и «{esc(b.pontic)}» (ID {b.id})")

    text = "🔍 <b>Проверка словаря на повторы</b>\n"
    if exact:
        text += f"\n<b>Одно и то же слово, отличается регистром ({len(exact)}):</b>\n"
        text += "\n".join(line(a, b) for a, b in exact[:12]) + "\n"
    if loose:
        text += f"\n<b>Отличаются только ударением ({len(loose)}):</b>\n"
        text += "\n".join(line(a, b) for a, b in loose[:12]) + "\n"
    text += "\nЛишнюю запись можно удалить кнопкой «🗑 Удалить слово»."
    await message.answer(text)


@router.message(F.text == akb.BTN_IMPORT)
async def import_start(message: Message, state: FSMContext):
    await drop_file(state)
    await state.clear()
    if dictionary_service.is_busy():
        await message.answer("⏳ Сейчас уже идёт замена словаря. Повтори через минуту.")
        return
    cleanup_old_files()
    await state.set_state(ImportStates.waiting_file)
    await message.answer(
        "📥 <b>Замена словаря из Excel</b>\n\n"
        "Отправь файл <b>.xlsx</b> с колонками:\n"
        "<code>Русское слово | Понтийское слово | Транскрипция | Значение / примечание</code>\n\n"
        "• понтийское слово — греческими буквами, транскрипция — русскими;\n"
        "• полные повторы строк бот уберёт сам, а противоречащие друг другу покажет;\n"
        f"• размер файла — до {MAX_FILE_MB} МБ;\n"
        "• <b>весь текущий словарь будет заменён</b> содержимым файла "
        "(перед этим сохранится резервная копия).\n\n"
        "Пустой шаблон: /template",
        reply_markup=akb.cancel_menu(),
    )


@router.message(ImportStates.waiting_file, F.document)
async def import_file(message: Message, state: FSMContext, bot: Bot):
    doc = message.document
    name = doc.file_name or "dictionary.xlsx"
    suffix = Path(name).suffix.lower()
    if suffix == ".xls":
        await message.answer("Формат .xls не поддерживается. Открой файл в Excel и сохрани как «Книга Excel (.xlsx)».")
        return
    if suffix != ".xlsx":
        await message.answer("Нужен файл Excel формата .xlsx. Попробуй ещё раз.")
        return
    if doc.file_size and doc.file_size > MAX_FILE_MB * 1024 * 1024:
        await message.answer(f"Файл слишком большой (максимум {MAX_FILE_MB} МБ).")
        return

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / f"{uuid.uuid4().hex}.xlsx"
    status = await message.answer("⏳ Проверяю файл…")

    try:
        await bot.download(doc, destination=path)
        parsed = await asyncio.to_thread(excel_service.parse_file, path)
    except ExcelError as exc:
        path.unlink(missing_ok=True)
        await status.edit_text(f"❌ {esc(exc)}\n\nИсправь файл и отправь его снова.")
        return
    except Exception:
        logging.exception("Ошибка обработки Excel")
        path.unlink(missing_ok=True)
        await status.edit_text("❌ Не удалось обработать файл. Подробности в логах бота.")
        return

    if not parsed.ok:
        path.unlink(missing_ok=True)
        await status.edit_text(
            f"❌ В файле найдены ошибки ({len(parsed.errors)}), замена невозможна:\n\n"
            f"{bullets(parsed.errors, 15)}\n\nИсправь файл и отправь его снова."
        )
        return

    diff = await dictionary_service.analyze_import(parsed.rows)
    await state.set_state(ImportStates.confirm)
    await state.update_data(import_path=str(path), import_name=name)
    label = "⚠️ Подтвердить замену (с предупреждениями)" if parsed.warnings else "✅ Подтвердить замену"
    await status.edit_text(build_summary(parsed, diff), reply_markup=akb.confirm_kb("imp", label))


@router.message(ImportStates.waiting_file, ~F.text.in_(NAV))
async def import_wrong_input(message: Message):
    await message.answer("Пришли Excel-файл (.xlsx) как документ или нажми «❌ Отмена».")


@router.callback_query(ImportStates.confirm, F.data == "imp:yes")
async def import_confirm(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    path, name = data.get("import_path"), data.get("import_name", "dictionary.xlsx")
    if not path or not Path(path).exists():
        await callback.answer("Файл не найден. Загрузи его заново.", show_alert=True)
        await state.clear()
        return
    if dictionary_service.is_busy():
        await callback.answer("Сейчас уже идёт замена словаря.", show_alert=True)
        return

    await callback.answer()
    await edit_safe(callback, "⏳ Заменяю словарь…")  # кнопок больше нет: двойное нажатие невозможно
    try:
        parsed = await asyncio.to_thread(excel_service.parse_file, path)
        diff = await dictionary_service.replace_dictionary(parsed.rows, name, callback.from_user.id)
    except BusyError:
        await edit_safe(callback, "⏳ Сейчас уже идёт замена словаря. Повтори позже.")
    except Exception:
        await edit_safe(callback, "❌ Ошибка при замене. Старый словарь остался без изменений.")
    else:
        await admin_log.log_action(
            callback.from_user.id,
            "dictionary_replace",
            f"{name}: всего {diff.total}, новых {diff.added}, изменено {diff.updated}, "
            f"удалено {diff.deleted}, повторов убрано {len(parsed.removed)}",
        )
        await edit_safe(
            callback,
            "✅ <b>Словарь заменён.</b>\n\n"
            f"Теперь в словаре: <b>{diff.total}</b> слов\n"
            f"Добавлено: {diff.added} · Изменено: {diff.updated} · Удалено: {diff.deleted}\n\n"
            "Пользователи уже ищут по новому словарю.",
        )
    finally:
        Path(path).unlink(missing_ok=True)
        await state.clear()
    await callback.message.answer("Выбери действие 👇", reply_markup=akb.admin_menu())


@router.callback_query(ImportStates.confirm, F.data == "imp:no")
async def import_cancel(callback: CallbackQuery, state: FSMContext):
    await drop_file(state)
    await state.clear()
    await callback.answer()
    await edit_safe(callback, "Замена словаря отменена. Текущий словарь не изменён.")
    await callback.message.answer("Выбери действие 👇", reply_markup=akb.admin_menu())