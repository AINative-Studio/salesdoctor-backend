"""In-process business-hours-config store, keyed by company_id.

SD-28 scope: give each company its own business-hours configuration
(timezone, work days, work hours), so speed-to-lead SLAs are judged
against *this* company's own working hours — not a hardcoded assumption —
same deliberate in-memory scope as app/stores/cleaning_rules.py (SD-14)
and app/stores/companies.py (SD-02), ahead of SD-04's real
dedicated-Postgres RLS table. Swapping this dict for the real table is
SD-04's job, not SD-28's.

Default per the issue (no better default specified anywhere in this
codebase): 9am-5pm, Monday-Friday, in the company's own timezone. Since no
earlier story recorded a company-level timezone field, the timezone lives
on this config itself (defaulting to UTC until a company sets it) rather
than being invented on the Company model.
"""
from __future__ import annotations

from typing import Dict, List

from pydantic import BaseModel, Field, field_validator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: Monday=0 ... Sunday=6, matching datetime.weekday().
DEFAULT_WORK_DAYS: List[int] = [0, 1, 2, 3, 4]
DEFAULT_START_HOUR = 9
DEFAULT_END_HOUR = 17
DEFAULT_TIMEZONE = "UTC"


class BusinessHours(BaseModel):
    """One company's business-hours configuration.

    - `timezone`: an IANA zone name (e.g. "America/New_York"). Defaults to
      UTC — the issue's own default ("the company's own timezone field")
      has nothing to fall back to until a company sets one here.
    - `work_days`: ISO weekdays considered "in business hours",
      Monday=0..Sunday=6. Defaults to Monday-Friday.
    - `start_hour` / `end_hour`: the working window on each work day, in
      24-hour local time in `timezone`. Defaults to 9-17 (9am-5pm).
    """

    timezone: str = Field(default=DEFAULT_TIMEZONE)
    work_days: List[int] = Field(default_factory=lambda: list(DEFAULT_WORK_DAYS))
    start_hour: int = Field(default=DEFAULT_START_HOUR, ge=0, le=23)
    end_hour: int = Field(default=DEFAULT_END_HOUR, ge=1, le=24)

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown timezone: {value!r}") from exc
        return value

    @field_validator("work_days")
    @classmethod
    def _validate_work_days(cls, value: List[int]) -> List[int]:
        for day in value:
            if day < 0 or day > 6:
                raise ValueError("work_days entries must be 0 (Monday) through 6 (Sunday)")
        return value

    @field_validator("end_hour")
    @classmethod
    def _validate_end_after_start(cls, end_hour: int, info) -> int:
        start_hour = info.data.get("start_hour")
        if start_hour is not None and end_hour <= start_hour:
            raise ValueError("end_hour must be after start_hour")
        return end_hour


def default_business_hours() -> BusinessHours:
    return BusinessHours()


business_hours_store: Dict[str, BusinessHours] = {}


def get_business_hours(company_id: str) -> BusinessHours:
    """This company's saved business hours, or the 9am-5pm Mon-Fri UTC
    default if it hasn't set any yet. Never falls back to another
    company's config."""
    return business_hours_store.get(company_id, default_business_hours())


def set_business_hours(company_id: str, hours: BusinessHours) -> BusinessHours:
    business_hours_store[company_id] = hours
    return hours
