import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from keyboard.quiz import again_kb, question_kb
from keyboard.user import BTN_QUIZ, MENU_BUTTONS, back_menu
from services import quiz_service
from states.quiz_states import QuizStates
from utils.helpers import esc

router = Router()


def question_text(question: dict, pos: int, total: int) -> str:
    return f"🎯 Вопрос {pos + 1} из {total}\n\nКак по-понтийски: <b>{esc(question['russian'])}</b>?"


async def send_question(target: Message, questions: list, pos: int):
    question = questions[pos]
    await target.answer(
        question_text(question, pos, len(questions)),
        reply_markup=question_kb(pos, question["options"]),
    )


async def start_round(target: Message, state: FSMContext):
    questions = await quiz_service.build_round()
    if not questions:
        await state.clear()
        await target.answer(
            f"Для викторины в словаре пока слишком мало слов (нужно хотя бы {quiz_service.MIN_WORDS} разных). "
            "Загляни позже 🙂"
        )
        return

    await state.set_state(QuizStates.playing)
    await state.update_data(quiz=questions, pos=0, score=0)
    await target.answer(
        f"🎯 <b>Викторина</b>\nВыбери правильный перевод. Вопросов: {len(questions)}.",
        reply_markup=back_menu(),
    )
    await send_question(target, questions, 0)


@router.message(F.text == BTN_QUIZ)
async def open_quiz(message: Message, state: FSMContext):
    await state.clear()
    await start_round(message, state)


@router.callback_query(F.data == "qz:again")
async def quiz_again(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await start_round(callback.message, state)


@router.callback_query(QuizStates.playing, F.data.startswith("qz:"))
async def quiz_answer(callback: CallbackQuery, state: FSMContext):
    _, pos_raw, option_raw = callback.data.split(":")
    data = await state.get_data()
    questions = data.get("quiz") or []
    pos = data.get("pos", 0)

    # Старые кнопки (вопрос уже отвечен или раунд закончился) ничего не делают
    if int(pos_raw) != pos or pos >= len(questions):
        await callback.answer("Этот вопрос уже закрыт.")
        return
    question = questions[pos]
    index = int(option_raw)
    if index >= len(question["options"]):
        await callback.answer()
        return

    chosen = question["options"][index]
    score = data.get("score", 0) + (1 if chosen["ok"] else 0)
    await state.update_data(pos=pos + 1, score=score)
    await callback.answer("Верно!" if chosen["ok"] else "Неверно")

    verdict = "✅ <b>Верно!</b>" if chosen["ok"] else f"❌ <b>Неверно.</b> Ты выбрал: {esc(chosen['pontic'])}"
    reveal = (
        f"🇷🇺 {esc(question['russian'])}\n"
        f"🇬🇷 <b>{esc(question['answer'])}</b>\n"
        f"🔊 {esc(question['transcription'])}"
    )
    if question["note"]:
        reveal += f"\n📝 {esc(question['note'])}"
    text = f"{question_text(question, pos, len(questions))}\n\n{verdict}\n\n{reveal}"
    try:
        await callback.message.edit_text(text)  # убирает кнопки, оставляя вопрос и ответ
    except TelegramBadRequest as exc:
        logging.warning("Не удалось обновить сообщение викторины: %s", exc)

    if pos + 1 < len(questions):
        await send_question(callback.message, questions, pos + 1)
        return

    await state.clear()
    total = len(questions)
    await callback.message.answer(
        f"🏁 <b>Викторина окончена!</b>\n\nРезультат: <b>{score} из {total}</b>",
        reply_markup=again_kb(),
    )


@router.message(QuizStates.playing, F.text, ~F.text.in_(MENU_BUTTONS))
async def quiz_wrong_input(message: Message):
    await message.answer("Выбери ответ кнопкой под вопросом или нажми «🔙 Назад в меню».")