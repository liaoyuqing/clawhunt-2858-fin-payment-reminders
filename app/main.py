"""FastAPI 入口：挂会员付款通知确认接口。

启动：uvicorn app.main:app（DATABASE_URL / PAYMENT_REMINDER_SCHEMA 由环境变量提供）。
"""
import logging

from fastapi import FastAPI

from app.api.crm.payment_notices import router as payment_notices_router
from app.core.logging import configure as configure_logging

configure_logging()
logger = logging.getLogger("payment_reminders.app")

app = FastAPI(
    title="Member Space Payment Reminders",
    version="1.0.0",
    description="到期/逾期提醒规则 + 企业微信内部通知 + 会员付款通知人工确认",
)
app.include_router(payment_notices_router)


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}
