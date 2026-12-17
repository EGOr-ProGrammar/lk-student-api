from fastapi import APIRouter, FastAPI

from app import dto
from app.admin import admin_page, router as admin_router, static_files
from app.api.auth import router as auth_router
from app.api.profile import router as profile_router
from app.errors import install_handlers
from app.journal import router as journal_router
from app.schedule import router as schedule_router

ERRORS = {code: {"model": dto.Error} for code in (401, 403, 404, 409, 422, 500)}
app = FastAPI(
    title="ЛК СПбГУТ — пилот",
    version="1.1.0",
    description="Расписание, посещаемость и оценки. Все учебные запросы требуют Bearer accessToken. Даты расписания относятся к часовому поясу вуза. Самостоятельная отметка: startsAt <= now < endsAt.",
    responses=ERRORS,
)
install_handlers(app)
api = APIRouter(prefix="/api/v1")
for router in (auth_router, profile_router, schedule_router, journal_router, admin_router):
    api.include_router(router)
app.include_router(api)
app.get("/admin", include_in_schema=False)(admin_page)
app.mount("/admin/static", static_files(), name="admin-static")
