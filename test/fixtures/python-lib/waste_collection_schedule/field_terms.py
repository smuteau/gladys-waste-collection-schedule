"""Stand-in of field_terms (Waste Collection Schedule 3.0): the standard
concepts a source binds its parameters to, with their labels (tests only)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FieldTerm:
    key: str
    labels: dict


MUNICIPALITY = FieldTerm("municipality", {"en": "Municipality", "fr": "Commune", "de": "Gemeinde"})
STREET = FieldTerm("street", {"en": "Street", "fr": "Rue", "de": "Straße"})
HOUSE_NUMBER = FieldTerm("house_number", {"en": "House number", "fr": "Numéro", "de": "Hausnummer"})
DISTRICT = FieldTerm("district", {"en": "District", "fr": "Quartier", "de": "Ortsteil"})

ALL_TERMS = [MUNICIPALITY, STREET, HOUSE_NUMBER, DISTRICT]
