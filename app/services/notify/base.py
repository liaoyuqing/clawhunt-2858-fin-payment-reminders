from dataclasses import dataclass, field
from typing import Protocol, Sequence


@dataclass
class SendResult:
    ok: bool
    transport: str
    msgid: str | None = None
    errcode: int = 0
    errmsg: str = "ok"
    payload: dict = field(default_factory=dict)


class NotificationClient(Protocol):
    transport: str

    def send_text_card(
        self, to_userids: Sequence[str], title: str, content: str, url: str | None
    ) -> SendResult: ...


class NotificationError(RuntimeError):
    pass
