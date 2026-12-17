from app.schedule.routes import schedule_routes
from app.schedule.service import ScheduleService

router = schedule_routes(ScheduleService())
