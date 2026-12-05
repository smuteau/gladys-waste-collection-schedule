"""Test source in the style of Waste Collection Schedule 3.0 that downloads a
file through the shared session: one `YYYY-MM-DD type` line per collection."""

import datetime

from waste_collection_schedule.base_source import BaseSource
from waste_collection_schedule.config_params import text_field


class Collection:
    def __init__(self, date, type):
        self.date = date
        self.type = type
        self.icon = None


class Source(BaseSource):
    TITLE = "Fake Download"
    DESCRIPTION = "Test source: a file to download"
    URL = None
    COUNTRY = "fr"

    PARAMS = (text_field("url", "URL"),)

    def fetch(self):
        response = self.session.get(self.params["url"])
        if not response.ok:
            raise ConnectionError(f"HTTP {response.status_code}")
        lines = [line.split(" ", 1) for line in response.text.splitlines() if line.strip()]
        return [Collection(datetime.date.fromisoformat(day), kind) for day, kind in lines]
