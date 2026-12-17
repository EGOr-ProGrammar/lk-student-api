from fastapi import APIRouter

from app.journal.attendance import attendance_routes
from app.journal.grades import grade_routes

router = APIRouter()
router.include_router(attendance_routes())
router.include_router(grade_routes())
