from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.admin.catalog import CatalogService, catalog_routes
from app.admin.courses import CourseService, course_routes
from app.admin.lessons import LessonService, lesson_routes
from app.admin.users import UserService, user_routes
from app.auth import require_roles

WEB = Path(__file__).parent / "web"


def build_router() -> APIRouter:
    """Services are constructed here and passed into the route modules. No container."""
    router = APIRouter(prefix="/admin", dependencies=[Depends(require_roles("admin"))])
    router.include_router(user_routes(UserService()))
    router.include_router(catalog_routes(CatalogService()))
    router.include_router(course_routes(CourseService()))
    router.include_router(lesson_routes(LessonService()))
    return router


router = build_router()


def admin_page():
    return HTMLResponse((WEB / "index.html").read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


def static_files():
    return StaticFiles(directory=WEB)
