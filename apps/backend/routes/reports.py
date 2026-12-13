from datetime import date
from io import BytesIO

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, StreamingResponse
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from sqlalchemy import Date, cast, func, select

from .. import schedule
from ..models import Account, Audit, Booking, Client, Slot
from ..web import DB, Form, Problem, authorize, csrf, page

router = APIRouter()
STATUSES = {
    "active": "Активные",
    "cancelled": "Отменённые",
    "attended": "Посещения",
    "no_show": "Неявки",
}


def period(query):
    if "from" not in query and "to" not in query:
        today = schedule.now().astimezone(schedule.MSK).date()
        return today, today
    try:
        (start,), (end,) = query.getlist("from"), query.getlist("to")
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if first <= last and first.isoformat() == start and last.isoformat() == end:
            return first, last
    except ValueError:
        pass
    raise Problem(400, "Укажите обе даты в формате ГГГГ-ММ-ДД. Начало должно быть не позже конца.")


@router.get("/")
def statistics(request: Request, db: DB):
    try:
        user = authorize(request, db, "statistics.read")
    except Problem:
        return RedirectResponse("/login", 303)
    first, last = period(request.query_params)
    day = cast(func.timezone(schedule.MSK.key, Slot.starts_at), Date)
    counts = dict(
        db.execute(
            select(Booking.status, func.count())
            .join(Slot)
            .where(day.between(first, last))
            .group_by(Booking.status)
        ).all()
    )
    return page(
        request,
        "statistics.html",
        user=user,
        csrf=csrf(request),
        first=first,
        last=last,
        counts=counts,
        total=sum(counts.values()),
        statuses=STATUSES,
    )


ACTIONS = {
    "owner.create": "Создан владелец",
    "team.create": "Добавлен участник",
    "team.active.True": "Доступ восстановлен",
    "team.active.False": "Доступ заблокирован",
    "team.role.employee": "Назначена роль сотрудника",
    "team.role.admin": "Назначена роль администратора",
    "schedule.create": "Создано событие",
    "schedule.settings": "Изменены настройки",
    "schedule.sessions": "Изменены сеансы",
    "schedule.close": "Закрыт приём",
    "schedule.days": "Изменено расписание",
    "schedule.fill": "Применён шаблон",
    "client.create": "Создана карточка",
    "client.edit": "Изменены контакты",
    "booking.create": "Создана запись",
    "booking.move": "Перенос записи",
    "booking.cancel": "Отмена записи",
    "booking.attended": "Отмечено посещение",
    "booking.no_show": "Отмечена неявка",
    "clients.export": "Выгрузка Excel",
}
OBJECTS = {
    "account": "Участник",
    "booking": "Запись",
    "event": "Событие",
    "client": "Клиент",
    "export": "Выгрузка",
}


@router.get("/audit")
def audit(request: Request, db: DB):
    user = authorize(request, db, "audit.read")
    rows = db.execute(
        select(Audit, Account.login)
        .join(Account)
        .order_by(Audit.created_at.desc(), Audit.id.desc())
    )
    return page(
        request,
        "audit.html",
        user=user,
        csrf=csrf(request),
        rows=rows,
        actions=ACTIONS,
        objects=OBJECTS,
        msk=schedule.MSK,
    )


def workbook(people):
    book = Workbook()
    sheet = book.active
    sheet.title = "Клиенты"
    sheet.append(["ID", "ФИО", "Телефон", "Почта"])
    sheet.freeze_panes = "A2"
    for column, width in zip("ABCD", (12, 38, 24, 40)):
        sheet.column_dimensions[column].width = width
    count = 0
    for count, (cid, *contacts) in enumerate(people, 1):
        sheet.cell(count + 1, 1, cid)
        for column, value in enumerate(contacts, 2):
            if value is not None:
                cell = sheet.cell(count + 1, column, ILLEGAL_CHARACTERS_RE.sub("", value))
                cell.data_type = "s"
    stream = BytesIO()
    book.save(stream)
    stream.seek(0)
    return stream, count


@router.post("/clients/export")
def export_clients(request: Request, db: DB, form: Form):
    user = authorize(request, db, "clients.export", form)
    people = db.execute(
        select(Client.id, Client.full_name, Client.phone, Client.email).order_by(Client.id)
    )
    stream, count = workbook(people)
    # Номер записи журнала служит идентификатором выгрузки. Файл не сохраняется.
    export_id = db.scalar(select(func.nextval(func.pg_get_serial_sequence("audit_log", "id"))))
    db.add(
        Audit(
            id=export_id,
            actor_id=user.id,
            role=user.role,
            action="clients.export",
            object_type="export",
            object_id=export_id,
            export_rows=count,
        )
    )
    db.commit()
    return StreamingResponse(
        iter(lambda: stream.read(65536), b""),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="clients.xlsx"'},
    )
