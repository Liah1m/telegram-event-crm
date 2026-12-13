import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from . import reminders, telegram
from .routes import access, clients, reports, schedule
from .web import FRONT, Problem, page


@asynccontextmanager
async def lifespan(app):
    cleanup = asyncio.create_task(telegram.cleanup())
    stop = asyncio.Event()
    worker = asyncio.create_task(reminders.run(stop)) if os.getenv("TELEGRAM_BOT_TOKEN") else None
    try:
        yield
    finally:
        stop.set()
        cleanup.cancel()
        await asyncio.gather(cleanup, return_exceptions=True)
        if worker:
            await worker


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=FRONT / "static"), name="static")
app.include_router(schedule.router)
# /clients/export должен предшествовать /clients/{cid}.
app.include_router(reports.router)
app.include_router(clients.router)
app.include_router(telegram.router)
app.include_router(access.router)


@app.exception_handler(Problem)
async def error_page(request: Request, exc: Problem):
    return page(request, "error.html", exc.status, error=exc.message)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
