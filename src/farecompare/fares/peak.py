"""Peak-hour detection per the Phase 4 spec.

Windows (local time):
- Mon-Fri 7-9 am
- Mon-Fri 5-7 pm
- Fri/Sat 9 pm - 2 am  (rolls over: Sat early-morning still counts as Fri-night)

We use the user-supplied datetime's wall-clock hour. If no datetime is
supplied we use the system local time, which is fine for a CLI / API demo —
production would want explicit timezone handling per ride origin."""

from __future__ import annotations

from datetime import datetime
from typing import Optional


def is_peak_hour(when: Optional[datetime] = None) -> bool:
    when = when or datetime.now()
    weekday = when.weekday()  # Mon=0 ... Sun=6
    hour = when.hour

    # Weekday morning rush: Mon-Fri 7-9 am (treat 7:00 inclusive, 9:00 exclusive)
    if 0 <= weekday <= 4 and 7 <= hour < 9:
        return True
    # Weekday evening rush: Mon-Fri 5-7 pm
    if 0 <= weekday <= 4 and 17 <= hour < 19:
        return True
    # Late-night window starting Fri or Sat at 9 pm
    if weekday in (4, 5) and hour >= 21:  # Fri or Sat 9 pm onward
        return True
    # Continuation into Sat or Sun before 2 am
    if weekday in (5, 6) and hour < 2:    # Sat or Sun 0-2 am
        return True
    return False
