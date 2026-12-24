"""Bridge between the Node.js integration and the Waste Collection Schedule
library (https://github.com/mampfes/hacs_waste_collection_schedule, MIT).

One request per process: a JSON object on stdin, a JSON object on stdout.
Logs of the sources go to stderr. The Node side spawns this script with
`python -I` (isolated mode), so the library path is added here explicitly.

Requests:
  {"command": "fetch", "source": "Bordeaux", "country": "France",
   "address": {"city", "postcode", "street", "number", "url"},
   "args": {"key": "value"}, "language": "fr"}
    -> {"ok": true, "title": "Bordeaux", "module": "opendata_bordeauxmetropole_fr",
        "standard_types": true,
        "collections": [{"date": "2026-10-15", "type": "Recycling", "icon": "mdi:recycle",
                         "type_id": "recyclables", "label": "Emballages"}],
        "type_names": {"recyclables": ["Recycling", "Recyclage", "Wertstoffe", "Reciclaje"]}}
    The source is a module name, the title of an entry of sources.json, or
    empty (found from the town). The address fields go to the parameters of
    the source that mean the same thing (FIELD_PARAMS), `args` (the advanced
    `key=value` of the user) last; a French INSEE code is looked up from the
    town (geo.api.gouv.fr). From Waste Collection Schedule 3.0, the standard
    waste types of a source are named in `language` (in English without one,
    or for a language the library lacks); such a type also comes with its id
    (`type_id`) and its names in the languages of Gladys (`type_names`), so
    the integration can tell it whatever the language. `label` is what the
    provider calls it (its name before 3.0), `standard_types` whether the
    library has standard types at all (3.0).
  {"command": "search", "query": "bordeaux", "limit": 8}
    -> {"ok": true, "total": 3, "results": [{"title", "country", "module",
          "default_params", "params": [{"name", "required", "field", "label"}],
          "docs_url"}]}
  {"command": "version"}
    -> {"ok": true, "version": "2.35.0", "sources": 978}

Errors: {"ok": false, "kind": "not_found" | "no_source" | "ambiguous" | "missing"
         | "bad_args" | "fetch" | "request",
         "error": "message", "argument": "street" (optional),
         "label": {"fr": "Rue"} (optional), "suggestions": ["..."] (optional),
         "missing": [{"name", "field", "label"}] (optional)}
"""

import ast
import datetime
import hashlib
import importlib
import json
import logging
import os
import sys
import time
import unicodedata
import urllib.parse
import urllib.request

LIB_DIR = os.environ.get("WCS_LIB_DIR", "/app/python/lib")
sys.path.insert(0, LIB_DIR)

PACKAGE = "waste_collection_schedule"
MAX_ERROR = 500
MAX_SUGGESTIONS = 20
MAX_CANDIDATES = 10
GEO_API = os.environ.get("WCS_GEO_API", "https://geo.api.gouv.fr")
GEO_TIMEOUT_S = 10

# The files that 3.0 sources download (a calendar PDF, an ICS file) are kept
# here with the version the server gave them (ETag, Last-Modified): the next
# fetch only asks whether they changed, and a "304 Not Modified" costs a few
# hundred bytes instead of the file. No folder, no cache.
CACHE_DIR = os.environ.get("WCS_CACHE_DIR", "")
CACHE_MAX_BYTES = 10 * 1024 * 1024
# Downloaded in full again after a week, should a server wrongly answer 304;
# forgotten after a month without use (last half-year's calendar).
CACHE_REVALIDATE_S = 7 * 24 * 3600
CACHE_FORGET_S = 30 * 24 * 3600

# The languages of Gladys: the names of a standard waste type in each of them
# let the renames and the hidden types written in any of them match it.
GLADYS_LANGUAGES = ("en", "fr", "de", "es")

# The parameter names the sources use for each field of the form. Names are
# matched exactly, never guessed: a source whose parameters are not here gets
# them from the advanced `key=value` field.
FIELD_PARAMS = {
    "city": {
        "city", "town", "ort", "municipality", "commune", "city_name", "gemeinde",
        "stadt", "locality", "suburb", "kommune", "comune", "gmina", "miasto",
        "plaats", "woonplaats", "ville", "place", "village",
    },
    "postcode": {
        "postcode", "post_code", "postal_code", "zip", "zip_code", "zipcode", "plz",
        "postleitzahl", "postnummer", "postnr", "cap",
    },
    "street": {
        "street", "street_name", "streetname", "strasse", "road", "rue", "via",
        "ulica", "gatenavn", "straat", "gata",
    },
    "number": {
        "house_number", "housenumber", "number", "street_number", "hausnummer",
        "hnr", "house_no", "huisnummer", "nr", "hausnr", "house_num",
    },
    "address": {"address", "street_address", "full_address", "adresse", "indirizzo"},
    "url": {"url", "ics_url", "calendar_url"},
    "insee": {"insee_code", "code_insee", "insee"},
}
PARAM_FIELD = {name: field for field, names in FIELD_PARAMS.items() for name in names}

# Waste Collection Schedule 3.0 sources declare each parameter as a standard
# concept bound to their own name (`street(field="strassenname")`): the
# concept (a `field_terms` key) gives the form field when the name is not in
# FIELD_PARAMS. Only for free text: a select or a cascade expects the ids or
# the options of the provider, not what the user typed.
TERM_FIELDS = {
    "municipality": "city",
    "city": "city",
    "street": "street",
    "house_number": "number",
    "postcode": "postcode",
    "address": "address",
}
TEXT_WIDGETS = {"text", "postcode", "address"}


def respond(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, default=str))
    sys.stdout.write("\n")
    sys.stdout.flush()


def fail(kind, error, **extra):
    payload = {"ok": False, "kind": kind, "error": str(error)[:MAX_ERROR]}
    payload.update({key: value for key, value in extra.items() if value is not None})
    return payload


def source_file(module):
    return os.path.join(LIB_DIR, PACKAGE, "source", f"{module}.py")


def valid_module_name(module):
    return (
        isinstance(module, str)
        and 0 < len(module) <= 100
        and all(ch.isalnum() or ch in "_-" for ch in module)
    )


def fetch(request):
    args = request.get("args") or {}
    address = request.get("address") or {}
    if not isinstance(args, dict) or not isinstance(address, dict):
        return fail("bad_args", "the arguments must be a JSON object")
    address = {key: str(value).strip() for key, value in address.items() if value is not None}

    found = resolve_source(request.get("source"), request.get("country"), address)
    if not found["ok"]:
        return found
    module_name = found["module"]

    try:
        module = importlib.import_module(f"{PACKAGE}.source.{module_name}")
    except Exception as error:  # a source with a missing dependency
        return fail("not_found", f"cannot load source {module_name}: {error}")

    params, labels = describe_source(module_name, module)
    fields = {param["name"]: param["field"] for param in params if param["field"]}
    built = build_args(params, found["default_params"], address, args, labels)
    if not built["ok"]:
        return built
    args = built["args"]
    language = display_language(request.get("language"))

    exceptions = importlib.import_module(f"{PACKAGE}.exceptions")
    try:
        source = module.Source(**args)
        if pipeline_class(module) is not None:
            use_cache(source)
    except TypeError as error:
        return fail("bad_args", error)
    except exceptions.SourceArgumentException as error:
        return argument_error(error, labels, fields)
    except exceptions.SourceArgumentExceptionMultiple as error:
        return fail("bad_args", error.message, argument=", ".join(error.arguments))
    except Exception as error:
        return fail("bad_args", error)

    try:
        entries = source.fetch()
    except exceptions.SourceArgumentException as error:
        return argument_error(error, labels, fields)
    except exceptions.SourceArgumentExceptionMultiple as error:
        return fail("bad_args", error.message, argument=", ".join(error.arguments))
    except Exception as error:
        logging.getLogger(__name__).debug("fetch failed", exc_info=True)
        return fail("fetch", f"{type(error).__name__}: {error}")

    try:
        waste_types = importlib.import_module(f"{PACKAGE}.waste_types")
    except ImportError:  # older than 3.0: no standard waste types
        waste_types = None
    collections = []
    type_names = {}
    for entry in entries or []:
        date = entry.date
        if isinstance(date, datetime.datetime):
            date = date.date()
        # 3.0: a standard waste type is named in the display language asked
        # for (English otherwise). Older versions have no such thing.
        set_language = getattr(entry, "set_display_language", None)
        if language and callable(set_language):
            set_language(language)
        waste_type = str(entry.type or "").strip()
        if not waste_type:
            continue
        collection = {"date": date.isoformat(), "type": waste_type, "icon": entry.icon or None}
        type_id = standard_type(waste_types, entry, waste_type, language)
        if type_id:
            collection["type_id"] = type_id
            if type_id not in type_names:
                type_names[type_id] = list(
                    dict.fromkeys(
                        waste_types.display_name(entry.waste_type, name_language)
                        for name_language in GLADYS_LANGUAGES
                    )
                )
        label = str(getattr(entry, "original_label", None) or "").strip()
        if label:
            collection["label"] = label
        collections.append(collection)
    result = {
        "ok": True,
        # A 3.0 source holds its metadata on the class, an older one on the module.
        "title": found["title"]
        or getattr(module, "TITLE", None)
        or getattr(getattr(module, "Source", None), "TITLE", None)
        or module_name,
        "module": module_name,
        "collections": collections,
    }
    if waste_types is not None:
        result["standard_types"] = True
    if type_names:
        result["type_names"] = type_names
    return result


def standard_type(waste_types, entry, name, language):
    """The id of a standard 3.0 waste type shown under its own name, else None.

    A type the library does not know keeps the label of the provider in every
    language (its id is that label), and a source may give a standard type a
    name of its own: for both, the name already identifies the type.
    """
    waste_type = getattr(entry, "waste_type", None)
    if waste_types is None or waste_type is None:
        return None
    if waste_type.id not in {known.id for known in getattr(waste_types, "ALL_TYPES", ())}:
        return None
    if name != waste_types.display_name(waste_type, language):
        return None
    return waste_type.id


class CachedSession:
    """The session of a 3.0 source, with conditional GET requests.

    A file the server gave an ETag or a Last-Modified date is stored in
    CACHE_DIR; the next GET of the same request asks the server whether it
    changed (If-None-Match, If-Modified-Since) and, on "304 Not Modified",
    the source gets the stored file as if it had been downloaded. Everything
    else (POST, pages the server forbids to store, files without a version)
    goes to the session unchanged.
    """

    def __init__(self, session, folder):
        self._session = session
        self._folder = folder

    def __getattr__(self, name):
        return getattr(self._session, name)

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def request(self, method, url, **kwargs):
        if str(method).upper() != "GET" or kwargs.get("stream"):
            return self._session.request(method, url, **kwargs)
        key = cache_key(url, kwargs)
        meta = read_cache_meta(self._folder, key)
        headers = dict(kwargs.get("headers") or {})
        if meta and time.time() - meta.get("stored", 0) < CACHE_REVALIDATE_S:
            if meta.get("etag"):
                headers["If-None-Match"] = meta["etag"]
            if meta.get("last_modified"):
                headers["If-Modified-Since"] = meta["last_modified"]
        conditional = "If-None-Match" in headers or "If-Modified-Since" in headers
        response = self._session.request("GET", url, **{**kwargs, "headers": headers})
        if response.status_code == 304 and conditional:
            body = read_cache_body(self._folder, key)
            if body is not None:
                logging.getLogger(__name__).debug("not modified, from the cache: %s", url)
                return replay(response, meta, body)
            # The stored file is gone: download it again.
            response = self._session.request("GET", url, **kwargs)
        if response.status_code == 200:
            try:
                store_cache(self._folder, key, url, response)
            except Exception:  # the cache never breaks a fetch
                logging.getLogger(__name__).debug("cache not written", exc_info=True)
        return response


def use_cache(source):
    """Put the conditional cache in front of the session of a 3.0 source."""
    if not CACHE_DIR or not hasattr(source, "_session"):
        return
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        forget_old_cache(CACHE_DIR)
        source._session = CachedSession(source.session, CACHE_DIR)
    except Exception:
        logging.getLogger(__name__).debug("no cache", exc_info=True)


def cache_key(url, kwargs):
    request = [url] + [kwargs.get(name) for name in ("params", "headers", "data", "json")]
    text = json.dumps(request, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_cache_meta(folder, key):
    try:
        with open(os.path.join(folder, f"{key}.json"), encoding="utf-8") as handle:
            meta = json.load(handle)
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def read_cache_body(folder, key):
    path = os.path.join(folder, f"{key}.body")
    try:
        with open(path, "rb") as handle:
            body = handle.read()
        os.utime(os.path.join(folder, f"{key}.json"))  # still in use
        return body
    except OSError:
        return None


def store_cache(folder, key, url, response):
    etag = response.headers.get("ETag")
    last_modified = response.headers.get("Last-Modified")
    control = (response.headers.get("Cache-Control") or "").lower()
    body = response.content
    if not (etag or last_modified) or "no-store" in control or len(body) > CACHE_MAX_BYTES:
        return
    meta = {
        "url": str(url),
        "etag": etag,
        "last_modified": last_modified,
        "content_type": response.headers.get("Content-Type"),
        "stored": time.time(),
    }
    write_atomic(os.path.join(folder, f"{key}.body"), body)
    write_atomic(os.path.join(folder, f"{key}.json"), json.dumps(meta).encode("utf-8"))


def write_atomic(path, data):
    temporary = f"{path}.tmp"
    with open(temporary, "wb") as handle:
        handle.write(data)
    os.replace(temporary, path)


def replay(response, meta, body):
    """The 304 answer, turned into the 200 it stands for."""
    response.status_code = 200
    response.reason = "OK"
    response.ok = True
    response.content = body
    if meta.get("content_type") and not response.headers.get("Content-Type"):
        response.headers["Content-Type"] = meta["content_type"]
    return response


def forget_old_cache(folder):
    """Forget the files unused for a month, and what a killed process left
    behind: a temporary file, a body without its description. One process
    runs at a time, so none of them is being written."""
    limit = time.time() - CACHE_FORGET_S
    names = set(os.listdir(folder))
    for name in names:
        path = os.path.join(folder, name)
        stem, extension = os.path.splitext(name)
        try:
            if extension == ".tmp" or (extension == ".body" and f"{stem}.json" not in names):
                os.remove(path)
            elif extension == ".json" and os.path.getmtime(path) < limit:
                os.remove(path)
                if f"{stem}.body" in names:
                    os.remove(os.path.join(folder, f"{stem}.body"))
        except OSError:
            pass


def argument_error(error, labels=None, fields=None):
    suggestions = getattr(error, "suggestions", None)
    if suggestions is not None:
        suggestions = [str(item) for item in list(suggestions)[:MAX_SUGGESTIONS]]
    argument = getattr(error, "argument", None)
    return fail(
        "bad_args",
        getattr(error, "message", str(error)),
        argument=argument,
        field=(fields or {}).get(argument) or PARAM_FIELD.get(argument),
        label=(labels or {}).get(argument),
        suggestions=suggestions,
    )


def resolve_source(text, country, address):
    """The module (and the defaults of its sources.json entry) to use.

    A module name is taken as is (the configurations written before the
    form had address fields). Otherwise the entries of sources.json are
    searched, in the chosen country, by the given source or else by the town:
    the exact title first, then the titles starting with it, then the titles
    containing every word. A tie between entries that do not mean the same
    thing is an `ambiguous` error listing them, never a guess.
    """
    text = str(text or "").strip()
    if text and valid_module_name(text) and os.path.isfile(source_file(text)):
        return {"ok": True, "module": text, "title": None, "default_params": {}}
    query = text or address.get("city", "")
    if not query:
        if address.get("url"):
            return {"ok": True, "module": "ics", "title": None, "default_params": {}}
        return fail("no_source", "no source and no town")
    sources = load_json("sources.json")
    wanted = normalize(country or "")
    words = normalize(query).split()
    best = None
    for name, entries in sources.items():
        if wanted and normalize(name) != wanted:
            continue
        for entry in entries:
            title = normalize(entry.get("title", ""))
            if not all(word in title for word in words):
                continue
            joined = " ".join(words)
            rank = 0 if title == joined else 1 if title.startswith(joined) else 2
            if best is None or rank < best[0]:
                best = (rank, [(name, entry)])
            elif rank == best[0]:
                best[1].append((name, entry))
    if best is None:
        return fail("no_source", f"no source for {query}", query=query)
    candidates = best[1]
    distinct = {
        (entry.get("module"), json.dumps(entry.get("default_params") or {}, sort_keys=True))
        for _name, entry in candidates
    }
    if len(distinct) > 1:
        titles = sorted({f"{entry.get('title')} ({name})" for name, entry in candidates})
        return fail(
            "ambiguous",
            f"several sources for {query}",
            query=query,
            suggestions=titles[:MAX_CANDIDATES],
        )
    _name, entry = candidates[0]
    module = entry.get("module")
    if not valid_module_name(module) or not os.path.isfile(source_file(module)):
        return fail("not_found", f"unknown source: {module}")
    return {
        "ok": True,
        "module": module,
        "title": entry.get("title"),
        "default_params": entry.get("default_params") or {},
    }


def build_args(params, defaults, address, extra, labels):
    """The keyword arguments of Source(): the defaults of the sources.json
    entry, then the address fields under the names this source uses, then
    the advanced `key=value` of the user, which always win (an unknown key
    there is the user's mistake, reported by the source)."""
    given = dict(defaults)
    mapped = {}
    for param in params:
        field = param.get("field")
        if field and field not in mapped.values():
            mapped[param["name"]] = field
    fields_used = set(mapped.values())
    for name, field in mapped.items():
        if name in given or name in extra:
            continue
        if field == "address":
            value = compose_address(address, fields_used)
        elif field == "insee":
            continue
        else:
            value = address.get(field, "")
        if value:
            given[name] = value
    given.update(extra)

    for name, field in mapped.items():
        if field == "insee" and name not in given and address.get("city"):
            code = insee_code(address.get("city"), address.get("postcode"))
            if not code["ok"]:
                return code
            given[name] = code["code"]

    missing = [
        {"name": param["name"], "field": param.get("field"),
         "label": labels.get(param["name"])}
        for param in params
        if param["required"] and not param.get("var_keyword") and param["name"] not in given
    ]
    if missing:
        return fail(
            "missing",
            "missing: " + ", ".join(item["name"] for item in missing),
            missing=missing,
        )
    return {"ok": True, "args": given}


def compose_address(address, fields_used):
    """One address line: the number and the street, then the postcode and the
    town unless the source asks for them separately."""
    line = " ".join(part for part in (address.get("number"), address.get("street")) if part)
    tail = " ".join(
        address.get(field, "")
        for field in ("postcode", "city")
        if field not in fields_used and address.get(field)
    )
    return ", ".join(part for part in (line, tail) if part)


def insee_code(city, postcode=None):
    """The INSEE code of a French town, from the official geo API.

    Only the town and its postcode leave the container, never the street.
    """
    city = str(city).strip()
    if len(city) == 5 and (city.isdigit() or city[:2].upper() in ("2A", "2B")):
        return {"ok": True, "code": city.upper()}
    query = {"nom": city, "fields": "nom,code,codesPostaux", "boost": "population", "limit": "10"}
    if postcode:
        query["codePostal"] = str(postcode).strip()
    url = f"{GEO_API}/communes?{urllib.parse.urlencode(query)}"
    try:
        with urllib.request.urlopen(url, timeout=GEO_TIMEOUT_S) as response:
            towns = json.loads(response.read(1024 * 1024).decode("utf-8"))
    except Exception as error:
        return fail("fetch", f"INSEE code of {city}: {type(error).__name__}: {error}")
    if not isinstance(towns, list):
        towns = []
    exact = [town for town in towns if normalize(town.get("nom", "")) == normalize(city)]
    chosen = exact if exact else towns
    if len(chosen) == 1 and chosen[0].get("code"):
        return {"ok": True, "code": chosen[0]["code"]}
    suggestions = [
        f"{town.get('nom')} ({', '.join((town.get('codesPostaux') or [])[:3])})"
        for town in chosen[:MAX_SUGGESTIONS]
    ]
    return fail(
        "bad_args",
        f"town '{city}' not found" if not chosen else f"several towns named '{city}'",
        argument="insee_code",
        field="city",
        suggestions=suggestions or None,
    )


def param_labels(module):
    """`{param: {language: label}}` from PARAM_TRANSLATIONS of the source."""
    return labels_from(getattr(module, "PARAM_TRANSLATIONS", None))


def labels_from(translations):
    labels = {}
    if not isinstance(translations, dict):
        return labels
    for language, names in translations.items():
        if not isinstance(names, dict):
            continue
        for name, label in names.items():
            if isinstance(label, str) and label.strip():
                labels.setdefault(name, {})[str(language)] = label.strip()
    return labels


def normalize(text):
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return text.lower()


def parse_source(module):
    try:
        with open(source_file(module), encoding="utf-8") as handle:
            return ast.parse(handle.read())
    except (OSError, SyntaxError):
        return None


def source_params(module, tree=None):
    """Parameters of Source.__init__, read without importing the module."""
    tree = tree or parse_source(module)
    if tree is None:
        return []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Source":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                    return parameters_of(item.args)
    return []


def source_labels(tree):
    """PARAM_TRANSLATIONS of a source, read without importing it."""
    for node in tree.body if tree is not None else []:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "PARAM_TRANSLATIONS"
                    for target in node.targets)
        ):
            try:
                return labels_from(ast.literal_eval(node.value))
            except ValueError:
                return {}
    return {}


def describe_source(module_name, module=None):
    """`(params, labels)` of a source: `params` is `[{"name", "required",
    "field"}]` (`var_keyword` too for a `**kwargs`), `labels` is
    `{param: {language: label}}`.

    A Waste Collection Schedule 3.0 source (a BaseSource) declares its
    parameters in PARAMS, which only the imported class holds. An older one
    is read from the signature of Source.__init__ without importing it: the
    search lists several sources, and importing one may be slow or fail on a
    missing dependency.
    """
    tree = parse_source(module_name)
    if module is None and declares_params(tree):
        try:
            module = importlib.import_module(f"{PACKAGE}.source.{module_name}")
        except Exception:
            module = None
    pipeline = pipeline_class(module)
    if pipeline is not None:
        return pipeline_params(pipeline)
    params = [
        {**param, "field": PARAM_FIELD.get(param["name"])}
        for param in source_params(module_name, tree)
    ]
    labels = param_labels(module) if module is not None else source_labels(tree)
    return params, labels


def declares_params(tree):
    """Whether the Source class assigns PARAMS: a 3.0 source, read from its file."""
    for node in tree.body if tree is not None else []:
        if isinstance(node, ast.ClassDef) and node.name == "Source":
            for item in node.body:
                if isinstance(item, ast.Assign):
                    targets = item.targets
                elif isinstance(item, ast.AnnAssign):
                    targets = [item.target]
                else:
                    continue
                if any(isinstance(target, ast.Name) and target.id == "PARAMS"
                       for target in targets):
                    return True
    return False


def pipeline_class(module):
    """The Source class of a 3.0 source (a BaseSource), else None."""
    source = getattr(module, "Source", None)
    if not isinstance(source, type):
        return None
    try:
        base = importlib.import_module(f"{PACKAGE}.base_source").BaseSource
    except (ImportError, AttributeError):  # before 3.0
        return None
    return source if issubclass(source, base) else None


def pipeline_params(source):
    """`(params, labels)` from the PARAMS of a 3.0 source (config_params).

    A field must be given when its parameter is required, has no default and
    is not part of mutually exclusive groups (`alternatives`, which the
    source checks itself). The labels are those of the standard concepts, in
    every language of Waste Collection Schedule.
    """
    terms = term_keys()
    params = []
    labels = {}
    for param in getattr(source, "PARAMS", None) or ():
        widgets = {}
        for member in getattr(param, "members", None) or (param,):
            for name in member.fields:
                widgets[name] = member.widget
        labels.update(labels_from(param.labels))
        for name in param.fields:
            field = PARAM_FIELD.get(name)
            if field is None and widgets.get(name) in TEXT_WIDGETS:
                field = TERM_FIELDS.get(terms.get((labels.get(name) or {}).get("en")))
            params.append(
                {
                    "name": name,
                    "required": bool(param.required)
                    and not param.groups
                    and name not in param.defaults,
                    "field": field,
                }
            )
    return params, labels


def term_keys():
    """`{English label: concept}` of the standard fields of 3.0 (field_terms)."""
    try:
        terms = importlib.import_module(f"{PACKAGE}.field_terms").ALL_TERMS
    except (ImportError, AttributeError):
        return {}
    return {term.labels.get("en"): term.key for term in terms}


def display_language(value):
    """The language asked for the waste types (`fr`, `pt-BR`), else None."""
    if (
        isinstance(value, str)
        and 0 < len(value) <= 10
        and all(ch.isalpha() or ch == "-" for ch in value)
    ):
        return value
    return None


def parameters_of(arguments):
    positional = arguments.posonlyargs + arguments.args
    first_default = len(positional) - len(arguments.defaults)
    params = []
    for index, arg in enumerate(positional):
        if arg.arg == "self":
            continue
        params.append({"name": arg.arg, "required": index < first_default})
    for arg, default in zip(arguments.kwonlyargs, arguments.kw_defaults):
        params.append({"name": arg.arg, "required": default is None})
    if arguments.kwarg is not None:
        params.append({"name": arguments.kwarg.arg, "required": False, "var_keyword": True})
    return params


def load_json(name):
    path = os.path.join(LIB_DIR, name)
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except OSError:
        return {}


def search(request):
    query = normalize(request.get("query") or "").strip()
    limit = max(1, min(int(request.get("limit") or 8), 20))
    if len(query) < 2:
        return fail("request", "type at least 2 characters")
    words = query.split()
    sources = load_json("sources.json")
    metadata = load_json("source_metadata.json")
    matches = []
    for country, entries in sources.items():
        for entry in entries:
            haystack = normalize(f"{entry.get('title', '')} {entry.get('module', '')} {country}")
            if all(word in haystack for word in words):
                title = normalize(entry.get("title", ""))
                # Exact title first, then titles starting with the query.
                rank = 0 if title == query else 1 if title.startswith(query) else 2
                matches.append((rank, len(title), country, entry))
    matches.sort(key=lambda match: (match[0], match[1]))
    results = []
    params_cache = {}
    for _rank, _length, country, entry in matches[:limit]:
        module = entry.get("module")
        if module not in params_cache:
            params, labels = describe_source(module)
            params_cache[module] = [
                {
                    "name": param["name"],
                    "required": param["required"],
                    "field": param["field"],
                    "label": labels.get(param["name"]),
                }
                for param in params
                if not param.get("var_keyword")
            ]
        results.append(
            {
                "title": entry.get("title"),
                "country": country,
                "module": module,
                "default_params": entry.get("default_params") or {},
                "params": params_cache[module],
                "docs_url": (metadata.get(module) or {}).get("docs_url"),
            }
        )
    return {"ok": True, "total": len(matches), "results": results}


def version(_request):
    sources_dir = os.path.join(LIB_DIR, PACKAGE, "source")
    try:
        count = len([name for name in os.listdir(sources_dir) if name.endswith(".py")])
    except OSError:
        count = 0
    try:
        with open(os.path.join(LIB_DIR, "VERSION"), encoding="utf-8") as handle:
            lib_version = handle.read().strip()
    except OSError:
        lib_version = None
    return {"ok": True, "version": lib_version, "sources": count}


COMMANDS = {"fetch": fetch, "search": search, "version": version}


def main():
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if os.environ.get("WCS_DEBUG") else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        request = json.loads(sys.stdin.read() or "{}")
    except ValueError as error:
        respond(fail("request", f"invalid JSON request: {error}"))
        return
    handler = COMMANDS.get(request.get("command")) if isinstance(request, dict) else None
    if handler is None:
        respond(fail("request", "unknown command"))
        return
    try:
        respond(handler(request))
    except Exception as error:  # never a traceback on stdout
        logging.getLogger(__name__).debug("bridge error", exc_info=True)
        respond(fail("fetch", f"{type(error).__name__}: {error}"))


if __name__ == "__main__":
    main()
