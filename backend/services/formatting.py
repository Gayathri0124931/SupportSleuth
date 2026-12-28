"""One place that decides how money and dates look. The hallucination check compares
replies with evidence as text, so both sides must use the same format."""

from datetime import UTC, date, datetime, timedelta


def rupees(paise: int) -> str:
    return f"₹{paise / 100:,.2f}"


def day(value: datetime | None) -> str | None:
    return f"{value.day} {value:%b %Y}" if value else None


def business_days_between(start: datetime, end: datetime) -> int:
    """Whole weekdays that have passed after the start date."""
    current: date = start.astimezone(UTC).date()
    last = end.astimezone(UTC).date()
    count = 0
    while current < last:
        current += timedelta(days=1)
        count += current.weekday() < 5
    return count
