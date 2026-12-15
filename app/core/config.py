from pydantic_settings import BaseSettings, SettingsConfigDict
# loads secret passwords, API keys, and configuration settings from a hidden
# .env file into Python variables that the rest of your app can use.

class Settings(BaseSettings):

    APP_NAME: str = "SNIP"
    MIGRATION_DATABASE_URL: str
    DATABASE_URL: str
    SECRET_KEY: str
    SESSION_SECRET_KEY: str

    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    SMTP_HOST: str = "127.0.0.1"
    SMTP_PORT: int = 1025
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "snip@localhost"
    SMTP_FROM_NAME: str = "SNIP"
    SMTP_USE_TLS: bool = False

    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str
    MINIO_SECRET_KEY: str
    MINIO_BUCKET: str = "snip-qr-codes"
    MINIO_SECURE: bool = False

    FRONTEND_URL: str = "http://localhost:3000"
    SNIP_BASE_URL: str = "https://swipe-flyable-ferocity.ngrok-free.dev"
    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: str
    GOOGLE_REDIRECT_URI: str = (
        "https://swipe-flyable-ferocity.ngrok-free.dev"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
