from aiogram.fsm.state import State, StatesGroup

class TranslatorStates(StatesGroup):
               waiting_word = State()