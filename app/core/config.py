from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


# This fixed ten-year bound is a technical configuration limit, not a product
# lifetime policy. It is well above the 30-day default and does not depend on
# when the process imported this module; runtime expiry calculation still
# checks the actual current datetime before creating a session.
MAX_SESSION_LIFETIME_SECONDS = 10 * 365 * 24 * 60 * 60


class Settings(BaseSettings):
    app_name: str = "TutorFlow"
    app_env: Literal["production", "development", "local", "test"] = "production"

    database_url: str | None = Field(default=None, repr=False)
    postgres_user: str = "tutorflow"
    postgres_secret: SecretStr | None = Field(default=None, validation_alias="POSTGRES_PASSWORD")
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "tutorflow"
    programming_enabled: bool = False
    programming_redis_url: str = "redis://redis:6379/0"
    programming_runner_url: str = "http://runner:8090"
    dev_teacher_email: str = "anna@tutorflow.local"
    dev_student_email: str = "student@tutorflow.local"
    enable_dev_teacher_fallback: bool = False
    file_storage_path: str = "var/uploads"
    file_upload_max_bytes: int = Field(default=20 * 1024 * 1024, gt=0, le=20 * 1024 * 1024)
    session_lifetime_seconds: int = Field(
        default=43200,
        gt=0,
        le=MAX_SESSION_LIFETIME_SECONDS,
        description=(
            "Lifetime of a regular authentication session in seconds; the "
            "upper bound keeps datetime expiry calculations representable."
        ),
    )
    remember_session_lifetime_seconds: int = Field(
        default=2592000,
        gt=0,
        le=MAX_SESSION_LIFETIME_SECONDS,
        description=(
            "Lifetime of a remember-me authentication session in seconds; the "
            "upper bound keeps datetime expiry calculations representable."
        ),
    )

    @property
    def database_connection_url(self) -> URL:
        if self.database_url:
            return make_url(self.database_url)
        password = self.postgres_secret
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=password.get_secret_value() if password is not None else None,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @property
    def programming_available(self) -> bool:
        return self.programming_enabled and self.app_env in {"development", "local", "test"}

    @property
    def session_cookie_secure(self) -> bool:
        return self.app_env == "production"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
