"""Dates people and agents read, in the owner's time zone (ENGRAM_TIME_ZONE)."""

from datetime import datetime

from django.utils import timezone


def local(value: datetime) -> datetime:
    return timezone.localtime(value) if timezone.is_aware(value) else value


def local_iso(value: datetime | None) -> str | None:
    return local(value).isoformat() if value else None


def local_date(value: datetime) -> str:
    return local(value).date().isoformat()
