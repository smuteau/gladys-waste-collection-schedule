"""Stand-in of base_source (Waste Collection Schedule 3.0): a source is a
class whose parameters are its PARAMS, with no __init__ of its own (tests only)."""

from waste_collection_schedule.config_params import validate


class BaseSource:
    PARAMS = ()

    def __init__(self, **kwargs):
        values = dict(kwargs)
        for param in self.PARAMS:
            for name, default in param.defaults.items():
                if values.get(name) in (None, ""):
                    values[name] = default
        validate(self.PARAMS, values)
        self.params = values

    def fetch(self):
        raise NotImplementedError
