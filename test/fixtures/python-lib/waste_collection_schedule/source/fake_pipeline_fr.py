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
from waste_collection_schedule.waste_types import (
    GENERAL_WASTE,
    RECYCLABLES,
    display_name,
    preserved,
)


class Collection:
    """A collection of a standard waste type, named in the display language."""

    def __init__(self, date, waste_type, icon=None, original_label=None):
        self.date = date
        self.original_label = original_label
        self.waste_type = waste_type
        self.icon = icon
        self._language = "en"
        self._type_override = None

    def set_display_language(self, language):
        self._language = language

    def __setitem__(self, key, value):
        # As in the library: a source giving a standard type a name of its own.
        if key == "type":
            self._type_override = value

    @property
    def type(self):
        return self._type_override or display_name(self.waste_type, self._language)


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
        renamed = Collection(datetime.date(2026, 10, 19), GENERAL_WASTE)
        renamed["type"] = "Bac gris"
        return [
            Collection(datetime.date(2026, 10, 16), GENERAL_WASTE, "mdi:trash-can"),
            Collection(datetime.date(2026, 10, 17), RECYCLABLES, "mdi:recycle", "Emballages"),
            Collection(datetime.date(2026, 10, 18), preserved(described)),
            renamed,
        ]
