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
    COOKIE_SECURE: bool = True               # session cookies are sent over https only (browsers exempt http://localhost)
    COOKIE_SAMESITE: str = "lax"             # lax | strict | none

    SMTP_HOST: str = "127.0.0.1"
    SMTP_PORT: int = 1025
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "snip@localhost"
    SMTP_FROM_NAME: str = "SNIP"
    SMTP_USE_TLS: bool = False
    EMAIL_SMTP_TIMEOUT: int = 10
    EMAIL_MAX_ATTEMPTS: int = 4              #  1 try + retries at +10 s, +1 min, +10 min
    EMAIL_RETRY_DELAY_SCALE: float = 1.0     # 1.0 = real delays; a test or demo may shrink them

    REPORT_MAX_ATTEMPTS: int = 4             #  1 try + retries at +30 s, +2 min, +10 min
    REPORT_RETRY_DELAY_SCALE: float = 1.0    # 1.0 = real delays; a test or demo may shrink them
    REPORT_LINK_VALID_DAYS: int = 7          #  the download works for 7 days, then 410 Gone
    MINIO_REPORT_BUCKET: str = "snip-reports"

    # link.spike    : one code at 5x its normal rate; the 5,000/min per-code limit raises the same alert
    LINK_SPIKE_FACTOR: float = 5.0
    LINK_SPIKE_MIN_PER_MIN: int = 100        # ignore tiny numbers: 0 -> 3 clicks is not news
    LINK_SPIKE_BASELINE_MINUTES: int = 60    # "normal" = the average of the 60 minutes before
    LINK_SPIKE_COOLDOWN_SECONDS: int = 3600  # one alert per link per hour
    # System health
    DELAY_SCALE: float = 1.0                 # 1.0 = real waits for delayed messages; a test or demo may shrink them
    SHARE_NOTICE_BEFORE_SECONDS: int = 86400  #  tell people one day before a share ends
    HEALTH_SAMPLE_SECONDS: int = 15
    HEALTH_GROWTH_MINUTES: int = 5           # a queue that only grows for this long is a warning
    HEALTH_ALERT_COOLDOWN_SECONDS: int = 3600

    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str
    MINIO_SECRET_KEY: str
    MINIO_BUCKET: str = "snip-qr-codes"
    MINIO_SECURE: bool = False

    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    REDIS_PASSWORD: str = ""

    RABBITMQ_HOST: str = "localhost"
    RABBITMQ_PORT: int = 5672
    RABBITMQ_USER: str = "guest"          # RabbitMQ's own default; set the real ones in .env
    RABBITMQ_PASSWORD: str = "guest"
    RABBITMQ_VHOST: str = "/"
    RABBITMQ_MGMT_PORT: int = 15672          # management HTTP API (System health, tests)
    CLICK_BATCH_SIZE: int = 200              #  the click writer's batch (and prefetch)
    CLICK_BUFFER_SIZE: int = 1000            #  local buffer while the broker is down

    # ---- Rate limiting. Redis sliding window counters. ----------
    # Peers allowed to set X-Forwarded-For (comma-separated IPs). Anything
    # else is ignored and the socket address is used.
    TRUSTED_PROXIES: str = "127.0.0.1,::1"
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_REDIRECT_PER_IP_PER_MIN: int = 300
    RATE_LIMIT_REDIRECT_PER_CODE_PER_MIN: int = 5000
    RATE_LIMIT_AUTH_PER_EMAIL: int = 5
    RATE_LIMIT_AUTH_PER_IP: int = 20
    RATE_LIMIT_AUTH_WINDOW_SECONDS: int = 900          # 15 minutes
    RATE_LIMIT_API_PER_USER_PER_MIN: int = 120
    RATE_LIMIT_QUERY_TIMEOUT_MS: int = 100          # Redis call budget
    LINK_CACHE_SECONDS: int = 60                     # Redis cache of public link lookups
    LINK_STALE_SECONDS: int = 86400                  # last-known copy, used ONLY while Postgres is unreachable (lab drill 1)
    # Secret mixed into the stored click IP hash (privacy: no raw IPs).
    IP_HASH_SALT: str = ""

    FRONTEND_URL: str = "http://localhost:3000"
    SNIP_BASE_URL: str = "https://swipe-flyable-ferocity.ngrok-free.dev"
    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: str
    GOOGLE_REDIRECT_URI: str = (
        "https://swipe-flyable-ferocity.ngrok-free.dev"
    )

    model_config = SettingsConfigDict(env_file=".env",env_file_encoding="utf-8",extra="ignore")


settings = Settings()
