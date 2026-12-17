from app.journal.attendance import AttendanceService
from app.journal.grades import GradeService
from app.journal.policy import GradePolicy
from app.journal.routes import journal_routes

router = journal_routes(AttendanceService(), GradeService(GradePolicy()))
