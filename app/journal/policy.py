from app.config import settings
from app.errors import APIError
from app.journal.common import cleaned


class GradePolicy:
    """Apply an explicitly configured scale; never infer one from example grades."""

    def validate(self, value: str) -> str:
        value = cleaned(value, "value")
        allowed = settings().grade_values
        if allowed is not None and value not in allowed:
            raise APIError(
                422,
                "VALIDATION_ERROR",
                "Проверьте параметры запроса",
                {"value": "Оценка не входит в настроенную шкалу"},
            )
        return value
