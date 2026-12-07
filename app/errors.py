from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.dto import Error


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str, fields=None):
        self.status, self.code, self.message = status, code, message
        self.fields = fields or {}


def install_handlers(app: FastAPI):
    @app.exception_handler(APIError)
    async def api_error(request: Request, exc: APIError):
        return JSONResponse(
            status_code=exc.status,
            content=Error(code=exc.code, message=exc.message, field_errors=exc.fields).model_dump(
                by_alias=True
            ),
            headers={"WWW-Authenticate": "Bearer"} if exc.status == 401 else None,
        )

    @app.exception_handler(RequestValidationError)
    async def validation(request: Request, exc: RequestValidationError):
        # Never echo input, ctx, raw validation messages or request bodies (credentials).
        fields = {}
        for error in exc.errors():
            path = ".".join(str(p) for p in error["loc"][1:]) or "body"
            fields[path] = "Некорректное или отсутствующее значение"
        return await api_error(
            request, APIError(422, "VALIDATION_ERROR", "Проверьте параметры запроса", fields)
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        codes = {
            401: "UNAUTHENTICATED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            409: "CONFLICT",
            422: "VALIDATION_ERROR",
        }
        return await api_error(
            request,
            APIError(
                exc.status_code, codes.get(exc.status_code, "HTTP_ERROR"), "Запрос не может быть выполнен"
            ),
        )

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        return await api_error(request, APIError(500, "INTERNAL_ERROR", "Внутренняя ошибка сервера"))
