from sqlalchemy import func, select

from database.database import session_factory
from database.models import Ticket, TicketMessage


async def add_user_message(user_id: int, first_name: str, username: str | None, text: str):
    """Добавляет сообщение в открытый тикет пользователя или создаёт новый.

    Возвращает: (номер тикета, новый ли тикет, id сообщения в базе)."""
    async with session_factory() as session:
        async with session.begin():
            ticket = await session.scalar(
                select(Ticket)
                .where(Ticket.user_id == user_id, Ticket.status != "closed")
                .order_by(Ticket.id.desc())
                .limit(1)
            )
            is_new = ticket is None
            if ticket is None:
                ticket = Ticket(user_id=user_id, first_name=first_name, username=username)
                session.add(ticket)
                await session.flush()  # так тикет получает свой номер

            message = TicketMessage(ticket_id=ticket.id, sender="user", text=text)
            session.add(message)
            await session.flush()
            return ticket.id, is_new, message.id


async def save_group_message_id(message_id: int, group_message_id: int):
    async with session_factory() as session:
        async with session.begin():
            message = await session.get(TicketMessage, message_id)
            if message is not None:
                message.group_message_id = group_message_id


async def find_ticket_by_group_message(group_message_id: int) -> Ticket | None:
    """По номеру сообщения в группе находит тикет (нужно для ответа через Reply)."""
    async with session_factory() as session:
        msg = await session.scalar(
            select(TicketMessage)
            .where(TicketMessage.group_message_id == group_message_id)
            .order_by(TicketMessage.id.desc())
            .limit(1)
        )
        if msg is None:
            return None
        return await session.get(Ticket, msg.ticket_id)


async def save_admin_reply(ticket_id: int, text: str):
    """Сохраняет ответ админа; первый ответ переводит тикет в «В работе»."""
    async with session_factory() as session:
        async with session.begin():
            session.add(TicketMessage(ticket_id=ticket_id, sender="admin", text=text))
            ticket = await session.get(Ticket, ticket_id)
            if ticket is not None and ticket.status == "open":
                ticket.status = "in_progress"


async def set_status(ticket_id: int, status: str):
    """Меняет статус. Возвращает (тикет, изменился ли статус) или (None, False)."""
    async with session_factory() as session:
        async with session.begin():
            ticket = await session.get(Ticket, ticket_id)
            if ticket is None:
                return None, False
            if ticket.status == status:
                return ticket, False
            ticket.status = status
            return ticket, True


async def user_close(ticket_id: int, user_id: int) -> Ticket | None:
    """Пользователь закрывает свой тикет. None, если тикет чужой или уже закрыт."""
    async with session_factory() as session:
        async with session.begin():
            ticket = await session.get(Ticket, ticket_id)
            if ticket is None or ticket.user_id != user_id or ticket.status == "closed":
                return None
            ticket.status = "closed"
            return ticket


async def list_tickets(status: str | None, page_number: int, size: int):
    """Одна страница тикетов (новые сверху). Возвращает (тикеты, всего)."""
    stmt = select(Ticket)
    count_stmt = select(func.count()).select_from(Ticket)
    if status:
        stmt = stmt.where(Ticket.status == status)
        count_stmt = count_stmt.where(Ticket.status == status)

    async with session_factory() as session:
        total = int(await session.scalar(count_stmt) or 0)
        result = await session.scalars(
            stmt.order_by(Ticket.id.desc()).offset(max(0, page_number) * size).limit(size)
        )
        return list(result), total


async def get_ticket_with_messages(ticket_id: int):
    """Тикет и вся его переписка. (None, []), если тикета нет."""
    async with session_factory() as session:
        ticket = await session.get(Ticket, ticket_id)
        if ticket is None:
            return None, []
        result = await session.scalars(
            select(TicketMessage)
            .where(TicketMessage.ticket_id == ticket_id)
            .order_by(TicketMessage.id)
        )
        return ticket, list(result)