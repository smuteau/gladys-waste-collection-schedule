"""Test source in the style of Waste Collection Schedule 3.0: a BaseSource,
metadata on the class, parameters in PARAMS, standard waste types named in
the display language."""

import datetime

from waste_collection_schedule.base_source import BaseSource
from waste_collection_schedule.config_params import (
    alternatives,
    district,
    house_number,
    municipality,
    street,
    text_field,
)
from waste_collection_schedule.exceptions import SourceArgumentNotFoundWithSuggestions

NAMES = {
    "fr": {"General Waste": "Ordures ménagères", "Recycling": "Recyclage"},
    "de": {"General Waste": "Restmüll", "Recycling": "Wertstoffe"},
}


class Collection:
    def __init__(self, date, type, icon=None):
        self.date = date
        self._type = type
        self._language = "en"
        self.icon = icon

    def set_display_language(self, language):
        self._language = (language or "en").split("-")[0].lower()

    @property
    def type(self):
        return NAMES.get(self._language, {}).get(self._type, self._type)


class Source(BaseSource):
    TITLE = "Fake Pipeline"
    DESCRIPTION = "Test source: a Waste Collection Schedule 3.0 source"
    URL = None
    COUNTRY = "fr"

    PARAMS = (
        # Not a FIELD_PARAMS name: the town by its concept.
        municipality("commune_name"),
        street("rue", optional=True),
        # A concept that is no form field, with a default.
        district("secteur", default="nord"),
        # The concept of a street, but the id of a cascade: not the street.
        street("id_voie", widget="cascading_select", optional=True),
        alternatives([house_number("numero_maison")], [text_field("lot", "Lot")]),
    )

    def __init__(self, **kwargs):
        # Real work, as some 3.0 sources do: the signature tells nothing.
        super().__init__(**kwargs)
        self.params["commune_name"] = self.params["commune_name"].strip()

    def fetch(self):
        if self.params["commune_name"] != "Pipeville":
            raise SourceArgumentNotFoundWithSuggestions(
                "commune_name", self.params["commune_name"], ["Pipeville"]
            )
        # The arguments it got, as a waste type with no standard name.
        described = ";".join(
            f"{key}={value}" for key, value in sorted(self.params.items()) if value
        )
        return [
            Collection(datetime.date(2026, 10, 16), "General Waste", "mdi:trash-can"),
            Collection(datetime.date(2026, 10, 17), "Recycling", "mdi:recycle"),
            Collection(datetime.date(2026, 10, 18), described),
        ]
