"""Stand-in of config_params (Waste Collection Schedule 3.0): the PARAMS of a
source and their validation, as BaseSource.__init__ runs it (tests only)."""

from dataclasses import dataclass, field

from waste_collection_schedule.exceptions import (
    SourceArgumentExceptionMultiple,
    SourceArgumentRequired,
)
from waste_collection_schedule.field_terms import DISTRICT, HOUSE_NUMBER, MUNICIPALITY, STREET


@dataclass(frozen=True)
class ConfigParam:
    fields: dict
    labels: dict = field(default_factory=dict)
    widget: str = "text"
    required: bool = True
    defaults: dict = field(default_factory=dict)
    groups: tuple = ()
    members: tuple = ()


def _bind(term, wire, widget="text", optional=False, default=None):
    return ConfigParam(
        fields={wire: term.labels["en"]},
        labels={language: {wire: label} for language, label in term.labels.items()},
        widget=widget,
        required=not optional,
        defaults={} if default is None else {wire: default},
    )


def municipality(field="municipality", **options):
    return _bind(MUNICIPALITY, field, **options)


def street(field="street", **options):
    return _bind(STREET, field, **options)


def house_number(field="house_number", **options):
    return _bind(HOUSE_NUMBER, field, **options)


def district(field="district", **options):
    return _bind(DISTRICT, field, **options)


def text_field(name, label, optional=False):
    return ConfigParam(fields={name: label}, labels={"en": {name: label}}, required=not optional)


def alternatives(*groups):
    """Exactly one group of fields must be given, no single field is required."""
    fields, labels, members, names = {}, {}, [], []
    for group in groups:
        members.extend(group)
        names.append(tuple(name for param in group for name in param.fields))
        for param in group:
            fields.update(param.fields)
            for language, mapping in param.labels.items():
                labels.setdefault(language, {}).update(mapping)
    return ConfigParam(
        fields=fields,
        labels=labels,
        widget="alternatives",
        required=False,
        groups=tuple(names),
        members=tuple(members),
    )


def validate(params, values):
    for param in params:
        if param.groups:
            given = [
                group for group in param.groups
                if all(values.get(name) not in (None, "") for name in group)
            ]
            if len(given) != 1:
                raise SourceArgumentExceptionMultiple(
                    list(param.fields),
                    "provide exactly one of: "
                    + " or ".join("(" + " + ".join(group) + ")" for group in param.groups),
                )
        elif param.required:
            for name in param.fields:
                if values.get(name) in (None, ""):
                    raise SourceArgumentRequired(name, "this argument is required.")
