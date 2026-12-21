"""Request body for posting a notice."""

from typing import Literal, Optional

from pydantic import BaseModel, Field

# Five minutes is the shortest useful "back in a moment"; a year is the longest
# anyone should leave a banner up without looking at it again.
MIN_DURATION_MINUTES = 5
MAX_DURATION_MINUTES = 365 * 24 * 60


class NoticeIn(BaseModel):
    title: Optional[str] = Field(None, max_length=100)
    body: str = Field(..., min_length=1, max_length=1000)
    level: Literal["info", "warning", "critical"] = "info"
    duration_minutes: int = Field(..., ge=MIN_DURATION_MINUTES, le=MAX_DURATION_MINUTES)
