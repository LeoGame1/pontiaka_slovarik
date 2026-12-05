from aiogram.fsm.state import State, StatesGroup


class AddWordStates(StatesGroup):
    russian = State()
    pontic = State()
    transcription = State()
    note = State()
    confirm = State()


class DeleteWordStates(StatesGroup):
    ask_word = State()


class EditWordStates(StatesGroup):
    ask_word = State()
    choose_field = State()
    new_value = State()
    confirm = State()


class ViewStates(StatesGroup):
    ask_query = State()
    browsing = State()

class ImportStates(StatesGroup):
    waiting_file = State()
    confirm = State()