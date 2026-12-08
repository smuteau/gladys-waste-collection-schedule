"""Stand-in of the standard waste types of Waste Collection Schedule 3.0
(tests only)."""

from dataclasses import dataclass, field


@dataclass(frozen=True, eq=False)
class WasteType:
    id: str
    names: dict = field(default_factory=dict)


def display_name(waste_type, language="en"):
    names = waste_type.names
    language = (language or "en").split("-")[0].lower()
    return names.get(language) or names.get("en") or waste_type.id


def preserved(label):
    """A label the library does not know, the same in every language."""
    text = " ".join(str(label).strip().split())
    return WasteType(id=f"preserved:{text}", names={"en": text})


GENERAL_WASTE = WasteType(
    "general_waste", {"en": "General Waste", "fr": "Ordures ménagères", "de": "Restmüll"}
)
RECYCLABLES = WasteType(
    "recyclables", {"en": "Recycling", "fr": "Recyclage", "de": "Wertstoffe"}
)

ALL_TYPES = [GENERAL_WASTE, RECYCLABLES]
