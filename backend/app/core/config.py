from pydantic_settings import BaseSettings, SettingsConfigDict
class Settings(BaseSettings):
    APP_NAME: str = "Menmozhi Retail Platform"
    APP_ENV: str = "development"
    API_V1_PREFIX: str = "/api/v1"
    SECRET_KEY: str = "unsafe-development-key-change-me"
    ACCESS_TOKEN_MINUTES: int = 20
    REFRESH_TOKEN_DAYS: int = 14
    DATABASE_URL: str = "postgresql+psycopg://menmozhi:menmozhi_dev_password@localhost:5432/menmozhi_retail_utf8"
    VALKEY_URL: str = "redis://localhost:6379/0"
    ADMIN_EMAIL: str = "admin@example.com"
    # Explicitly promote an existing, operator-designated account at startup.
    SUPER_ADMIN_EMAIL: str = ""
    ADMIN_PASSWORD: str = "ChangeThis-Immediately-123!"
    ADMIN_FULL_NAME: str = "Initial Administrator"
    DISPLAY_TZ: str = "Asia/Kolkata"
    OTP_TTL_MINUTES: int = 10
    OTP_RESEND_SECONDS: int = 60
    # Plaintext OTP logging is sensitive; enable only for controlled troubleshooting.
    OTP_TERMINAL_LOG_ENABLED: bool = False
    CAPTCHA_TTL_MINUTES: int = 5
    OPENAI_API_KEY: str = ""
    MARKETPLACE_SEARCH_MODEL: str = "gpt-4o-mini"
    OPENAI_IMAGE_MODEL: str = "gpt-image-2.6-sunburst"
    OPENAI_TIMEOUT_SECONDS: int = 150
    OPENAI_MAX_RETRIES: int = 1
    GENLOOK_API_KEY: str = ""
    GENLOOK_API_BASE_URL: str = "https://api.genlook.app/tryon/v1"
    GENLOOK_TIMEOUT_SECONDS: int = 150
    PRUNA_API_KEY: str = ""
    PRUNA_API_BASE_URL: str = "https://api.pruna.ai"
    PRUNA_MODEL: str = "p-image-try-on"
    PRUNA_TIMEOUT_SECONDS: int = 150
    # Nano Banana 3 uses Google Cloud credentials, not an AI Studio API key.
    # The service-account JSON is encrypted when saved from the Super Admin dashboard.
    GEMINI_NANO_BANANA_3_CREDENTIALS_JSON: str = ""
    GEMINI_NANO_BANANA_3_PROJECT_ID: str = ""
    # Dedicated Fernet key used to encrypt provider keys saved by Super Admin.
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    AI_CREDENTIALS_ENCRYPTION_KEY: str = ""
    PAYMENT_MODE: str = "simulation"  # simulation | razorpay_test | razorpay_live
    RAZORPAY_MODE: str = "test"  # test | live (credential environment)
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""
    MENMOZHI_RAZORPAY_KEY_ID: str = ""
    MENMOZHI_RAZORPAY_KEY_SECRET: str = ""
    MENMOZHI_RAZORPAY_WEBHOOK_SECRET: str = ""
    COD_ENABLED: bool = False
    DEFAULT_SHIPPING_FEE: float = 0.0
    SMTP_HOST: str = ""
    SMTP_PORT: int = 465
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    SMTP_STARTTLS: bool = False
    SMTP_USE_SSL: bool = True
    RETAILER_WHATSAPP_NUMBER: str = ""
    WHATSAPP_ACCESS_TOKEN: str = ""
    WHATSAPP_PHONE_NUMBER_ID: str = ""
    WHATSAPP_API_VERSION: str = "v27.0"
    WHATSAPP_ORDER_TEMPLATE: str = "new_order_notification"
    WHATSAPP_APP_SECRET: str = ""
    WHATSAPP_VERIFY_TOKEN: str = ""
    CORS_ORIGINS: str = "http://localhost:5173"
    LOG_LEVEL: str = "INFO"
    APP_RELEASE: str = "phase8"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    @property
    def cors_list(self): return [x.strip() for x in self.CORS_ORIGINS.split(",") if x.strip()]
settings = Settings()
