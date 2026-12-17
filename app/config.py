from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    database_url: SecretStr
    jwt_secret: SecretStr
    app_env: str = "production"
    auto_seed: bool = False
    access_minutes: int = Field(default=15, gt=0)
    refresh_days: int = Field(default=30, gt=0)
    university_timezone: str = "Europe/Moscow"
    # No academic scale has been agreed in PDF/history. None preserves text values.
    grade_values: list[str] | None = None

    @model_validator(mode="after")
    def validate_settings(self):
        secret = self.jwt_secret.get_secret_value()
        if len(secret) < 32 or (self.app_env != "local" and secret.startswith("local-")):
            raise ValueError("Set JWT_SECRET to a random secret of at least 32 characters")
        if self.auto_seed and self.app_env != "local":
            raise ValueError("AUTO_SEED is allowed only with APP_ENV=local")
        ZoneInfo(self.university_timezone)
        if self.grade_values is not None:
            if not self.grade_values or any(
                not v or v != v.strip() or len(v) > 100 for v in self.grade_values
            ):
                raise ValueError(
                    "GRADE_VALUES must contain non-empty trimmed strings of up to 100 characters"
                )
            if len(set(self.grade_values)) != len(self.grade_values):
                raise ValueError("GRADE_VALUES must not contain duplicates")
        return self


@lru_cache
def settings():
    return Settings()
