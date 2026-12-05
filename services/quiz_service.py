import random

from sqlalchemy import select

from database.database import session_factory
from database.models import DictionaryEntry

MIN_WORDS = 4     # столько разных русских слов нужно, чтобы был выбор из вариантов
ROUND_SIZE = 10   # вопросов в одном раунде
OPTIONS = 4       # вариантов ответа


async def build_round(size: int = ROUND_SIZE) -> list[dict]:
    """Готовит весь раунд заранее. Возвращает список вопросов (пустой, если слов мало).

    Вопрос: {russian, answer, transcription, note, options: [{pontic, ok}]}.
    Только простые типы данных, чтобы раунд можно было хранить в памяти диалога."""
    async with session_factory() as session:
        entries = list(await session.scalars(select(DictionaryEntry)))

    # У одного русского слова может быть несколько переводов: группируем и считаем
    # верными все переводы слова, а неверные берём только у других слов
    groups: dict[str, list[DictionaryEntry]] = {}
    for entry in entries:
        groups.setdefault(entry.russian_norm, []).append(entry)
    if len(groups) < MIN_WORDS:
        return []

    questions = []
    for key in random.sample(list(groups), min(size, len(groups))):
        correct_entries = groups[key]
        correct = random.choice(correct_entries)
        correct_pontics = {e.pontic for e in correct_entries}

        # Неверные варианты: слова с другим русским значением и другим понтийским написанием
        pool: dict[str, DictionaryEntry] = {}
        for entry in entries:
            if entry.russian_norm != key and entry.pontic not in correct_pontics:
                pool.setdefault(entry.pontic, entry)
        wrong = random.sample(list(pool.values()), min(OPTIONS - 1, len(pool)))
        if not wrong:
            continue

        options = [correct] + wrong
        random.shuffle(options)
        questions.append({
            "russian": correct.russian,
            "answer": correct.pontic,
            "transcription": correct.transcription,
            "note": correct.note or "",
            "options": [{"pontic": o.pontic, "ok": o.pontic in correct_pontics} for o in options],
        })
    return questions