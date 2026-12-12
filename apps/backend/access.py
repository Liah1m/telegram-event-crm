import os
from getpass import getpass

from argon2 import PasswordHasher
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Account, Audit

ROLES = {"owner": "Владелец", "admin": "Администратор", "employee": "Сотрудник"}
ALL = frozenset(ROLES)
MANAGERS = {"owner", "admin"}
OWNER = {"owner"}
PERMISSIONS = {
    "schedule.read": ALL,
    "clients.read": ALL,
    "clients.edit": ALL,
    "bookings.create": ALL,
    "bookings.move": ALL,
    "bookings.cancel": ALL,
    "bookings.attendance": ALL,
    "statistics.read": ALL,
    "clients.export": OWNER,
    "audit.read": OWNER,
    "events.manage": MANAGERS,
    "schedule.manage": MANAGERS,
    "team.read": OWNER,
    "team.create": OWNER,
    "team.status": OWNER,
    "team.role": OWNER,
}
hasher = PasswordHasher()
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True, hide_parameters=True)


def allowed(user: Account, action: str) -> bool:
    return user.active and user.role in PERMISSIONS.get(action, ())


def new_account(login: str, password: str, role: str) -> Account:
    login = login.strip().casefold()
    if not login or len(login) > 80 or not login.isprintable():
        raise ValueError("Введите логин длиной до 80 символов.")
    if not password.strip() or len(password) > 1024:
        raise ValueError("Введите непустой пароль длиной до 1024 символов.")
    return Account(login=login, password_hash=hasher.hash(password), role=role)


def record(db: Session, actor: Account, action: str, target: Account):
    db.add(
        Audit(
            actor_id=actor.id,
            role=actor.role,
            action=action,
            object_type="account",
            object_id=target.id,
        )
    )


def bootstrap(db: Session, login: str, password: str):
    if db.scalar(select(Account.id).where(Account.role == "owner")):
        raise ValueError("Владелец уже создан.")
    owner = new_account(login, password, "owner")
    db.add(owner)
    db.flush()
    record(db, owner, "owner.create", owner)


if __name__ == "__main__":
    try:
        with Session(engine) as db, db.begin():
            if db.scalar(select(Account.id).where(Account.role == "owner")):
                raise ValueError("Владелец уже создан.")
            login = input("Логин владельца: ")
            password = getpass("Пароль: ")
            if password != getpass("Повторите пароль: "):
                raise ValueError("Пароли не совпадают.")
            bootstrap(db, login, password)
    except ValueError as exc:
        raise SystemExit(str(exc))
    except IntegrityError:
        raise SystemExit("Владелец или логин уже существует.")
    print("Владелец создан.")
