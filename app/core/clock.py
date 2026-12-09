from datetime import date, datetime
from zoneinfo import ZoneInfo


def today_in(tz_name: str, now: datetime | None = None) -> date:
    tz = ZoneInfo(tz_name)
    if now is None:
        now = datetime.now(tz)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=tz)
    else:
        now = now.astimezone(tz)
    return now.date()
