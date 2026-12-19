"""Offline contract for future Meta Ads Library observations. No network access."""

from datetime import date, datetime, timedelta
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AdObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: Literal["meta_ads_library"]
    source_run_id: str = Field(min_length=1, max_length=100)
    ad_id: str = Field(pattern=r"^[0-9]{1,50}$")
    page_id: str = Field(pattern=r"^[0-9]{1,50}$")
    advertiser: str = Field(min_length=1, max_length=300)
    query: str = Field(min_length=1, max_length=200)
    market: str = Field(pattern="^[A-Z]{2}$")
    captured_at: datetime
    delivery_start: date | None = None
    delivery_end: date | None = None
    status: Literal["active", "inactive", "unknown"] = "unknown"
    library_url: str
    creative_text: list[str] = Field(default_factory=list, max_length=50)
    research_media_ids: list[str] = Field(default_factory=list, max_length=50)
    opportunity_id: str | None = Field(default=None, pattern="^opp-[a-f0-9]{32}$")

    @model_validator(mode="after")
    def verify_origin(self):
        url = urlsplit(self.library_url)
        if (url.scheme != "https" or url.netloc not in ("www.facebook.com", "facebook.com")
                or url.path.rstrip("/") != "/ads/library" or parse_qs(url.query).get("id") != [self.ad_id]):
            raise ValueError("Supply the public Meta Ads Library source link.")
        if self.captured_at.utcoffset() != timedelta(0):
            raise ValueError("Capture time must use UTC.")
        if self.delivery_start and self.delivery_end and self.delivery_end < self.delivery_start:
            raise ValueError("Check the delivery dates.")
        if any(not key.startswith("research:meta:") for key in self.research_media_ids):
            raise ValueError("Ad creatives require research-only media IDs.")
        return self
