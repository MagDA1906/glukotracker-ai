"""Lengths of time as the backend gives them to the model."""

from datetime import timedelta


def format_duration(duration: timedelta) -> str:
    """Give whole minutes, half a minute rounded up, in hours and minutes.

    Never in days, so that the model has nothing to convert.
    """
    minutes = (duration + timedelta(seconds=30)) // timedelta(minutes=1)
    hours, minutes = divmod(minutes, 60)
    parts = [f"{hours} h"] if hours else []
    if minutes or not hours:
        parts.append(f"{minutes} min")

    return " ".join(parts)
