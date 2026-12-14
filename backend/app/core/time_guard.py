from datetime import datetime, time
from zoneinfo import ZoneInfo


class CutoffReached(RuntimeError):
    pass


def assert_customer_access_allowed(*, timezone: str, cutoff: str, now: datetime | None = None) -> None:
    tz = ZoneInfo(timezone)
    threshold = time.fromisoformat(cutoff)
    local_now = (now or datetime.now(tz)).astimezone(tz)
    if local_now.time().replace(tzinfo=None) >= threshold:
        raise CutoffReached("Customer source access/new upload prohibited by time cutoff")
