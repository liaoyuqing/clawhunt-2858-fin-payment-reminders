"""企业微信应用消息：真实客户端 + 发送桩。

通知接口未就绪（无 WECOM_CORP_ID / WECOM_APP_SECRET）时自动落到 StubWecomClient，
桩把每次调用写进内存队列，并由 reminder_job 落到 wecom_message_logs，便于断言"发了几次"。
"""
import json
import logging
import urllib.request
from typing import Sequence

from app.core.config import Settings, get_settings
from app.services.notify.base import SendResult

logger = logging.getLogger("payment_reminders.wecom")


def render_markdown(title: str, content: str, url: str | None) -> str:
    lines = [f"### {title}", content]
    if url:
        lines.append(f"[查看详情]({url})")
    return "\n".join(lines)


class StubWecomClient:
    transport = "stub"

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._seq = 0

    def send_text_card(
        self, to_userids: Sequence[str], title: str, content: str, url: str | None
    ) -> SendResult:
        self._seq += 1
        msgid = f"stub-{self._seq:06d}"
        record = {
            "msg_type": "markdown",
            "touser": "|".join(to_userids),
            "title": title,
            "content": content,
            "url": url,
            "msgid": msgid,
        }
        self.calls.append(record)
        return SendResult(ok=True, transport="stub", msgid=msgid, payload=record)

    def reset(self) -> None:
        self.calls.clear()
        self._seq = 0


class WecomClient:
    """真实企业微信应用消息客户端（凭据只从环境变量注入，不落盘）。"""

    transport = "wecom"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._token: str | None = None
        self._token_expires_at = 0.0

    def _access_token(self) -> str:
        import time

        if self._token and time.time() < self._token_expires_at:
            return self._token
        url = (
            f"{self.settings.wecom_token_url}?corpid={self.settings.wecom_corp_id}"
            f"&corpsecret={self.settings.wecom_secret}"
        )
        with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310
            body = json.loads(resp.read().decode("utf-8"))
        if body.get("errcode", 0) != 0:
            raise RuntimeError(f"wecom gettoken failed errcode={body.get('errcode')}")
        self._token = body["access_token"]
        self._token_expires_at = time.time() + int(body.get("expires_in", 7200)) - 120
        return self._token

    def send_text_card(
        self, to_userids: Sequence[str], title: str, content: str, url: str | None
    ) -> SendResult:
        markdown = render_markdown(title, content, url)
        payload = {
            "touser": "|".join(to_userids),
            "msgtype": "markdown",
            "agentid": int(self.settings.wecom_agent_id or 0),
            "markdown": {"content": markdown[:4000]},
        }
        req = urllib.request.Request(
            f"{self.settings.wecom_send_url}?access_token={self._access_token()}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
            body = json.loads(resp.read().decode("utf-8"))
        ok = body.get("errcode", -1) == 0
        return SendResult(
            ok=ok,
            transport="wecom",
            msgid=body.get("msgid"),
            errcode=int(body.get("errcode", -1)),
            errmsg=str(body.get("errmsg", "")),
            payload=payload,
        )


_stub_singleton = StubWecomClient()


def get_stub_client() -> StubWecomClient:
    return _stub_singleton


def build_client(settings: Settings | None = None):
    settings = settings or get_settings()
    if settings.wecom_configured:
        return WecomClient(settings)
    logger.info("wecom credentials absent, fallback to stub")
    return _stub_singleton
