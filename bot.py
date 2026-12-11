import asyncio
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, ErrorEvent, FSInputFile, Message

from config import ADMIN_IDS, BOT_TOKEN, CHANNEL_URL, SUPPORT_GROUP_ID
from database.database import init_db
from handlers import admin, admin_import, admin_tickets, daily
from keyboard.support import STATUS_TITLES, ticket_status_kb, user_ticket_kb
from keyboard.user import (
    BTN_ABOUT,
    BTN_BACK,
    BTN_SUPPORT,
    BTN_TRANSLATOR,
    CB_CHECK_SUB,
    MENU_BUTTONS,
    back_menu,
    main_menu,
    subscribe_kb,
    suggestions_kb,
)
from middlewares.subscription import SubscriptionMiddleware
from middlewares.tracking import TrackingMiddleware
from services import (
    admin_log,
    daily_scheduler,
    dictionary_service,
    subscription_service,
    ticket_service,
)
from states.support_states import SupportStates
from states.user_states import TranslatorStates
from utils.helpers import esc, format_entries, looks_pontic

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
LOG_DIR = BASE_DIR / "logs"


def setup_logging():
    """Лог идёт в терминал и в файл logs/bot.log (5 файлов по 5 МБ, старые стираются)."""
    LOG_DIR.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    file = RotatingFileHandler(LOG_DIR / "bot.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    file.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[console, file])


setup_logging()


def find_welcome_photo() -> Path | None:
    """Ищет assets/welcome.jpg (или .jpeg, .png, .webp)."""
    for ext in ("jpg", "jpeg", "png", "webp"):
        path = ASSETS_DIR / f"welcome.{ext}"
        if path.exists():
            return path
    return None


dp = Dispatcher()

# Порядок важен: сначала учёт пользователей, потом проверка подписки
tracking = TrackingMiddleware()
dp.message.outer_middleware(tracking)
dp.callback_query.outer_middleware(tracking)

dp.message.outer_middleware(SubscriptionMiddleware())
dp.callback_query.outer_middleware(SubscriptionMiddleware())

dp.include_router(admin.router)
dp.include_router(admin_import.router)
dp.include_router(admin_tickets.router)
dp.include_router(daily.router)

NOT_FOUND = (
    "К сожалению, такого слова пока нет в нашем словаре 😔\n\n"
    "Попробуй другое слово или отправь запрос в техническую поддержку, "
    "чтобы предложить его добавление."
)

TRANSLATOR_PROMPT = (
    "Напиши слово на русском языке, которое хочешь перевести.\n\n"
    "Можно и наоборот: напиши понтийское слово (греческими буквами) или его транскрипцию — "
    "я найду перевод на русский."
)


# ---------------------------------------------------------------- старт и подписка
async def send_welcome(message: Message):
    """Приветствие с картинкой и просьбой подписаться."""
    name = esc(message.from_user.first_name or "друг")
    caption = (
        f"Привет, {name}! 👋\n\n"
        "Добро пожаловать в Понтийский словарик!\n\n"
        "Здесь ты найдёшь переводы русских слов на понтийский язык "
        "и узнаешь, как они правильно произносятся.\n\n"
        "Чтобы пользоваться словарём, подпишись на наш Telegram-канал 👇"
    )
    photo = find_welcome_photo()
    if photo is None:
        logging.warning("Картинка приветствия не найдена в %s, отправляю только текст", ASSETS_DIR)
        await message.answer(caption, reply_markup=subscribe_kb(CHANNEL_URL))
        return

    try:
        await message.answer_photo(
            FSInputFile(photo),
            caption=caption,
            reply_markup=subscribe_kb(CHANNEL_URL),
        )
    except TelegramBadRequest:
        logging.exception("Telegram не принял картинку %s, отправляю только текст", photo)
        await message.answer(caption, reply_markup=subscribe_kb(CHANNEL_URL))


@dp.message(CommandStart())
async def start(message: Message, state: FSMContext, bot: Bot):
    await state.clear()

    if await subscription_service.is_subscribed(bot, message.from_user.id):
        name = esc(message.from_user.first_name or "друг")
        await message.answer(
            f"Привет, {name}! 👋\n\nВыбери раздел в меню 👇",
            reply_markup=main_menu(message.from_user.id in ADMIN_IDS),
        )
        return

    await send_welcome(message)


@dp.message(Command("welcome"))
async def preview_welcome(message: Message):
    """Только для админов: показывает приветствие, чтобы проверить картинку и текст."""
    if message.from_user.id in ADMIN_IDS:
        await send_welcome(message)


@dp.callback_query(F.data == CB_CHECK_SUB)
async def check_subscription(callback: CallbackQuery, bot: Bot):
    if not await subscription_service.is_subscribed(bot, callback.from_user.id):
        await callback.answer(
            "Ты ещё не подписался на наш канал. Подпишись, чтобы получить доступ к словарику",
            show_alert=True,
        )
        return

    await callback.answer("Подписка подтверждена ✅")
    await callback.message.answer(
        "Спасибо за подписку! 🎉 Теперь словарик открыт. Выбери раздел в меню 👇",
        reply_markup=main_menu(callback.from_user.id in ADMIN_IDS),
    )


# ---------------------------------------------------------------- меню
@dp.message(F.text == BTN_TRANSLATOR)
async def open_translator(message: Message, state: FSMContext):
    await state.set_state(TranslatorStates.waiting_word)
    await message.answer(TRANSLATOR_PROMPT, reply_markup=back_menu())


@dp.message(F.text == BTN_SUPPORT)
async def open_support(message: Message, state: FSMContext):
    await state.set_state(SupportStates.waiting_message)
    await message.answer(
        "Опиши свой вопрос или расскажи об ошибке одним сообщением — "
        "я передам его администраторам.",
        reply_markup=back_menu(),
    )


@dp.message(F.text == BTN_ABOUT)
async def about(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "ℹ️ «Понтийский словарик» помогает находить переводы "
        "русских слов на понтийский язык и наоборот."
    )


@dp.message(F.text == BTN_BACK)
async def back_to_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Главное меню 👇",
        reply_markup=main_menu(message.from_user.id in ADMIN_IDS),
    )


# ---------------------------------------------------------------- поддержка: пользователь
@dp.message(SupportStates.waiting_message, F.text, ~F.text.in_(MENU_BUTTONS))
async def support_message(message: Message, bot: Bot):
    text = message.text.strip()
    if len(text) > 3000:
        await message.answer("Сообщение слишком длинное (максимум 3000 символов). Сократи, пожалуйста.")
        return

    user = message.from_user
    ticket_id, is_new, db_message_id = await ticket_service.add_user_message(
        user.id, user.first_name or "", user.username, text
    )

    username = f"@{esc(user.username)}" if user.username else "—"
    if is_new:
        header = "🆘 <b>НОВОЕ ОБРАЩЕНИЕ</b>"
    else:
        header = f"💬 <b>НОВОЕ СООБЩЕНИЕ В ТИКЕТЕ #{ticket_id}</b>"
    group_text = (
        f"{header}\n\n"
        f"Номер тикета: <b>#{ticket_id}</b>\n\n"
        f"Пользователь: {esc(user.first_name)}\n"
        f"Username: {username}\n"
        f"Telegram ID: <code>{user.id}</code>\n\n"
        f"Сообщение:\n«{esc(text)}»\n\n"
        "<i>Чтобы ответить, используй Reply на это сообщение.</i>"
    )

    try:
        sent = await bot.send_message(
            SUPPORT_GROUP_ID, group_text, reply_markup=ticket_status_kb(ticket_id)
        )
    except TelegramAPIError:
        logging.exception("Не удалось отправить тикет #%s в группу", ticket_id)
        await message.answer(
            f"Обращение #{ticket_id} сохранено, но передать его администраторам "
            "прямо сейчас не получилось. Ответ может прийти позже."
        )
        return

    await ticket_service.save_group_message_id(db_message_id, sent.message_id)
    if is_new:
        await message.answer(f"Спасибо! Обращение <b>#{ticket_id}</b> создано. Администратор ответит прямо здесь.")
    else:
        await message.answer(f"Сообщение добавлено к обращению <b>#{ticket_id}</b>.")


@dp.message(SupportStates.waiting_message, ~F.text)
async def support_not_text(message: Message):
    await message.answer("Пока я принимаю только текстовые сообщения. Опиши вопрос словами 🙏")


@dp.callback_query(F.data.startswith("support:reply:"))
async def user_reply_button(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SupportStates.waiting_message)
    await callback.answer()
    await callback.message.answer(
        "Напиши ответ одним сообщением — я передам его администратору.",
        reply_markup=back_menu(),
    )


@dp.callback_query(F.data.startswith("support:close:"))
async def user_close_button(callback: CallbackQuery, state: FSMContext, bot: Bot):
    ticket_id = int(callback.data.split(":")[2])
    ticket = await ticket_service.user_close(ticket_id, callback.from_user.id)
    await state.clear()
    if ticket is None:
        await callback.answer("Это обращение уже закрыто или недоступно.", show_alert=True)
        return

    await callback.answer("Обращение закрыто")
    await callback.message.answer(
        f"✅ Обращение #{ticket_id} закрыто.",
        reply_markup=main_menu(callback.from_user.id in ADMIN_IDS),
    )
    try:
        await bot.send_message(
            SUPPORT_GROUP_ID, f"✅ Пользователь {esc(ticket.first_name)} закрыл тикет #{ticket_id}."
        )
    except TelegramAPIError:
        logging.warning("Не удалось сообщить группе о закрытии тикета #%s", ticket_id)


# ---------------------------------------------------------------- поддержка: админы в группе
@dp.message(F.chat.id == SUPPORT_GROUP_ID, F.reply_to_message, F.text)
async def admin_reply(message: Message, bot: Bot):
    """Reply админа на сообщение с тикетом -> ответ уходит пользователю в личку."""
    if message.from_user.id not in ADMIN_IDS:
        return  # отвечать пользователям могут только админы из .env

    ticket = await ticket_service.find_ticket_by_group_message(message.reply_to_message.message_id)
    if ticket is None:
        return  # обычная переписка в группе, не ответ на тикет

    if ticket.status == "closed":
        await message.reply(
            f"⚠️ Тикет #{ticket.id} закрыт, ответ не отправлен. "
            "Нажми «🔄 Открыть» под тикетом и ответь снова."
        )
        return

    try:
        await bot.send_message(
            ticket.user_id,
            f"📩 <b>Администратор ответил на твоё обращение</b> (тикет #{ticket.id})\n\n{esc(message.text)}",
            reply_markup=user_ticket_kb(ticket.id),
        )
    except TelegramForbiddenError:
        await message.reply(f"⚠️ Тикет #{ticket.id}: пользователь заблокировал бота, ответ не доставлен.")
        return
    except TelegramAPIError:
        logging.exception("Не удалось доставить ответ по тикету #%s", ticket.id)
        await message.reply(f"⚠️ Не удалось доставить ответ по тикету #{ticket.id}. Подробности в логах бота.")
        return

    await ticket_service.save_admin_reply(ticket.id, message.text)
    await admin_log.log_action(message.from_user.id, "ticket_reply", f"тикет #{ticket.id}")
    await message.reply(f"✅ Ответ отправлен пользователю (тикет #{ticket.id}).")


@dp.callback_query(F.data.startswith("tks:"))
async def change_ticket_status(callback: CallbackQuery, bot: Bot):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Эта кнопка доступна только администраторам.", show_alert=True)
        return

    _, ticket_id_raw, status = callback.data.split(":")
    ticket_id = int(ticket_id_raw)
    ticket, changed = await ticket_service.set_status(ticket_id, status)
    if ticket is None:
        await callback.answer("Тикет не найден.", show_alert=True)
        return
    if not changed:
        await callback.answer("Этот статус уже установлен.")
        return

    await callback.answer(f"Статус: {STATUS_TITLES[status]}")
    await admin_log.log_action(
        callback.from_user.id, "ticket_status", f"тикет #{ticket_id} → {STATUS_TITLES[status]}"
    )
    await callback.message.reply(
        f"Тикет #{ticket_id}: статус изменён на «{STATUS_TITLES[status]}» "
        f"({esc(callback.from_user.full_name)})."
    )
    if status == "closed":
        try:
            await bot.send_message(
                ticket.user_id,
                f"✅ Твоё обращение #{ticket_id} закрыто. "
                "Если останутся вопросы — напиши в поддержку снова.",
            )
        except TelegramAPIError:
            logging.warning("Не удалось уведомить пользователя о закрытии тикета #%s", ticket_id)


# ---------------------------------------------------------------- переводчик
@dp.message(TranslatorStates.waiting_word, F.text, ~F.text.in_(MENU_BUTTONS))
async def search_word(message: Message):
    query = message.text.strip()
    if len(query) > 100:
        await message.answer("Слишком длинный запрос. Напиши слово или короткую фразу.")
        return

    # Запрос греческими буквами: ищем среди понтийских слов и показываем русский перевод
    if looks_pontic(query):
        found = await dictionary_service.search_by_pontic(query)
        if found:
            await message.answer(f"🔎 <b>Найдено по понтийскому слову:</b>\n\n{format_entries(found)}")
        else:
            await message.answer(NOT_FOUND)
        return

    # 1. Точное совпадение с русским словом
    entries = await dictionary_service.search(query)
    if entries:
        await message.answer(f"🔎 <b>Результат поиска:</b>\n\n{format_entries(entries)}")
        return

    # 2. Точное совпадение с транскрипцией
    by_transcription = await dictionary_service.search_by_transcription(query)
    if by_transcription:
        await message.answer(f"🔎 <b>Найдено по транскрипции:</b>\n\n{format_entries(by_transcription)}")
        return

    # 3. Другие формы слова
    similar = await dictionary_service.search_similar(query)
    if similar:
        await message.answer(
            f"🔎 Точного совпадения со словом «{esc(query)}» нет, "
            f"но нашлись близкие формы:\n\n{format_entries(similar)}"
        )
        return

    # 4. Слово внутри выражений
    in_phrases = await dictionary_service.search_in_phrases(query)
    if in_phrases:
        await message.answer(
            f"🔎 Слово «{esc(query)}» встречается в выражениях:\n\n{format_entries(in_phrases)}"
        )
        return

    # 5. Подсказки на случай опечатки
    suggestions = await dictionary_service.suggest_spelling(query)
    if suggestions:
        await message.answer(
            NOT_FOUND + "\n\nМожет быть, ты имел в виду 👇",
            reply_markup=suggestions_kb(suggestions),
        )
        return

    await message.answer(NOT_FOUND)


@dp.callback_query(F.data.startswith("sug:"))
async def pick_suggestion(callback: CallbackQuery):
    entry = await dictionary_service.get_entry(int(callback.data.split(":")[1]))
    if entry is None:
        await callback.answer("Слово не найдено. Возможно, словарь обновили.", show_alert=True)
        return
    entries = await dictionary_service.search(entry.russian)
    await callback.answer()
    await callback.message.answer(f"🔎 <b>Результат поиска:</b>\n\n{format_entries(entries)}")


# ---------------------------------------------------------------- ошибки и запуск
@dp.error()
async def on_error(event: ErrorEvent):
    """Любая необработанная ошибка: пишем в лог и вежливо отвечаем, а не молчим."""
    logging.exception("Необработанная ошибка в обработчике", exc_info=event.exception)
    update = event.update
    try:
        if update.message is not None:
            await update.message.answer("Что-то пошло не так 😔 Попробуй ещё раз или вернись в меню командой /start.")
        elif update.callback_query is not None:
            await update.callback_query.answer("Что-то пошло не так. Попробуй ещё раз.", show_alert=True)
    except TelegramAPIError:
        pass
    return True


async def main():
    await init_db()
    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    # Фоновая задача: раз в минуту проверяет, не пора ли отправить слово дня
    daily_task = asyncio.create_task(daily_scheduler.run(bot))
    try:
        await dp.start_polling(bot)
    finally:
        daily_task.cancel()


asyncio.run(main())