"""Stand-in of base_source (Waste Collection Schedule 3.0): a source is a
class whose parameters are its PARAMS, with no __init__ of its own, and that
downloads through one shared session (tests only)."""

import urllib.error
import urllib.request

from waste_collection_schedule.config_params import validate


class Response:
    def __init__(self, status_code, headers, content):
        self.status_code = status_code
        self.reason = ""
        self.ok = status_code < 400
        self.headers = headers
        self.content = content

    @property
    def text(self):
        return self.content.decode("utf-8")


class Session:
    """A plain urllib client, standing for the curl_cffi session of 3.0."""

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def request(self, method, url, headers=None, **_kwargs):
        request = urllib.request.Request(url, method=method, headers=dict(headers or {}))
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return Response(answer.status, answer.headers, answer.read())
        except urllib.error.HTTPError as error:  # 304 too
            return Response(error.code, error.headers, error.read())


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
        self._session = None

    @property
    def session(self):
        if self._session is None:
            self._session = Session()
        return self._session

    def fetch(self):
        raise NotImplementedError
