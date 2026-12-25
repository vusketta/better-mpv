"""Validation shared by live viewing events and imported journal records."""
from datetime import date
import re

SESSION_ID = re.compile(r"^[A-Za-z0-9_.-]{1,96}$")


def finite_number(value, default=0.0):
    try:
        if value is None or isinstance(value, bool):
            return default
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if number == number and abs(number) != float("inf") else default


def parse_day(value):
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def epoch_seconds(value, default):
    number = finite_number(value, 0.0)
    if number < 946684800 or number > 4102444800:  # разумные даты 2000–2100
        return default
    return number
