from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import ADMIN_IDS, DAILY_HOUR, DAILY_MINUTE, UTC_OFFSET
from keyboard.user import BTN_DAILY, daily_kb
from services import daily_service

router = Router()


async def build_view(user_id: int):
    """Текст и кнопка: сегодняшнее слово + состояние рассылки."""
    entries = await daily_service.word_for(daily_service.local_now().date())
    enabled = await daily_service.is_enabled(user_id)

    text = daily_service.daily_text(entries) if entries else "В словаре пока нет слов."
    if enabled:
        text += (
            f"\n\n🔔 Рассылка включена: новое слово приходит каждый день в "
            f"{DAILY_HOUR:02d}:{DAILY_MINUTE:02d} (UTC{UTC_OFFSET:+d})."
        )
    else:
        text += "\n\n🔕 Рассылка выключена."
    return text, daily_kb(enabled)


@router.message(F.text == BTN_DAILY)
async def open_daily(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await build_view(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "daily:toggle")
async def toggle_daily(callback: CallbackQuery):
    enabled = await daily_service.toggle(callback.from_user.id)
    await callback.answer("Рассылка включена ✅" if enabled else "Рассылка отключена")
    text, kb = await build_view(callback.from_user.id)
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass  # «message is not modified» при двойном нажатии не страшен


@router.message(Command("dailyreset"))
async def reset_today(message: Message):
    """Только для админов: стирает отметку «сегодня уже отправлено» (чтобы повторить тест)."""
    if message.from_user.id not in ADMIN_IDS:
        return
    await daily_service.reset_day(daily_service.local_now().date().isoformat())
    await message.answer("Отметка за сегодня сброшена: рассылка может сработать снова.")