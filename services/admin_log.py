import logging

from sqlalchemy import select

from database.database import session_factory
from database.models import AdminAction
from services import admin_log, dictionary_service, excel_service

ACTION_TITLES = {
    "dictionary_add": "➕ Добавил слово",
    "dictionary_edit": "✏️ Изменил слово",
    "dictionary_delete": "🗑 Удалил слово",
    "dictionary_replace": "📥 Заменил словарь из Excel",
    "dictionary_export": "📤 Выгрузил словарь",
    "ticket_reply": "💬 Ответил на тикет",
    "ticket_status": "🔄 Сменил статус тикета",
}


async def log_action(admin_id: int, action: str, details: str = ""):
    """Записывает действие админа. Сбой журнала не должен ломать саму операцию."""
    try:
        async with session_factory() as session:
            async with session.begin():
                session.add(AdminAction(admin_id=admin_id, action=action, details=details[:1000]))
    except Exception:
        logging.exception("Не удалось записать действие в журнал")


async def recent(limit: int = 20) -> list[AdminAction]:
    async with session_factory() as session:
        result = await session.scalars(
            select(AdminAction).order_by(AdminAction.id.desc()).limit(limit)
        )
        return list(result)