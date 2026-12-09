import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    database_url: str = _env("DATABASE_URL")
    test_schema: str = _env("PAYMENT_REMINDER_SCHEMA", "payrem_test")
    reminder_tz: str = _env("PAYMENT_REMINDER_TZ", "Asia/Shanghai")
    wecom_corp_id: str = _env("WECOM_CORP_ID")
    wecom_agent_id: str = _env("WECOM_AGENT_ID")
    wecom_secret: str = _env("WECOM_APP_SECRET")
    wecom_token_url: str = _env(
        "WECOM_TOKEN_URL", "https://qyapi.weixin.qq.com/cgi-bin/gettoken"
    )
    wecom_send_url: str = _env(
        "WECOM_SEND_URL", "https://qyapi.weixin.qq.com/cgi-bin/message/send"
    )
    member_portal_base_url: str = _env(
        "MEMBER_PORTAL_BASE_URL", "https://portal.example.internal"
    )
    outbox_expire_days: int = int(_env("OUTBOX_EXPIRE_DAYS", "7"))

    @property
    def wecom_configured(self) -> bool:
        return bool(self.wecom_corp_id and self.wecom_secret)


def get_settings() -> Settings:
    return Settings()
