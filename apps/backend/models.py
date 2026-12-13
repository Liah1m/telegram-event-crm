from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("role IN ('owner','admin','employee')"),
        CheckConstraint("role <> 'owner' OR active"),
        Index("one_owner", "role", unique=True, postgresql_where=text("role = 'owner'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(12))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class WebSession(Base):
    __tablename__ = "web_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Audit(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    role: Mapped[str] = mapped_column(String(12))
    action: Mapped[str] = mapped_column(Text)
    object_type: Mapped[str] = mapped_column(Text)
    object_id: Mapped[int]
    from_session_id: Mapped[int | None]
    to_session_id: Mapped[int | None]
    export_rows: Mapped[int | None]


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("cancel_before_minutes >= 0"),
        CheckConstraint("reminder_minutes > 0"),
        CheckConstraint("btrim(name) <> ''"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    fields: Mapped[list[dict]] = mapped_column(JSONB)
    cancel_before_minutes: Mapped[int]
    reminder_minutes: Mapped[int | None]
    settings_version: Mapped[int] = mapped_column(default=1)
    revision: Mapped[int] = mapped_column(default=1)


class Slot(Base):
    __tablename__ = "slots"
    __table_args__ = (UniqueConstraint("event_id", "starts_at"), CheckConstraint("capacity > 0"))
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    capacity: Mapped[int]
    open: Mapped[bool] = mapped_column(default=True)


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    full_name: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("status IN ('active','cancelled','attended','no_show')"),
        CheckConstraint("source IN ('web','telegram')"),
        Index(
            "one_active_booking",
            "session_id",
            "client_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("slots.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    cancel_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    settings_version: Mapped[int]
    assignment_version: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(Text, default="active")
    request_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    source: Mapped[str] = mapped_column(Text)
    answers: Mapped[list[dict]] = mapped_column(JSONB, default=list)


class TelegramDialog(Base):
    __tablename__ = "telegram_dialogs"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    state: Mapped[dict] = mapped_column(JSONB, default=dict)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class TelegramUpdate(Base):
    __tablename__ = "telegram_updates"
    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)


class Reminder(Base):
    __tablename__ = "reminders"
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"), primary_key=True)
    assignment_version: Mapped[int] = mapped_column(primary_key=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    state: Mapped[str] = mapped_column(Text, default="pending")
