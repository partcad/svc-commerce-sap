#
# svc-commerce-sap, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A catalogue served by SAP Commerce, for PartCAD: a repository plugin to 'enrich'.

SAP Commerce (Hybris) is what many manufacturers' web shops and catalogues are
built on, and its storefronts are built from one REST API, OCC
(``https://<host>/occ/v2/<base site>/...``), which their pages ask in the
visitor's browser and so answers anybody: ``products/<code>``,
``products/search?query=<text>:relevance:<facet>:<value>``, and
``catalogs/<catalog>/<version>``, the category tree. What OCC has no standard
for is the 3D model of a product: each site adds a search of its own for its
CAD files. So this plugin takes everything that differs from one site to the
next as parameters, and is declared once, as //pub/svc/commerce/sap's
'sap_commerce', with none of them set, to be enriched by every catalogue that
is served this way, in this package or in another::

    repositories:
      maker:
        type: enrich
        source: //pub/svc/commerce/sap:sap_commerce
        with:
          api: https://api.example.com/occ/v2/shop
          modelSearch: "{api}/cadSearch"
          modelQuery: "q:{query} page:{page} format:json"
          index: https://raw.githubusercontent.com/<owner>/<repository>/main/catalogs/index.json
          ...

What it serves is a part per product code that has a 3D model, built from that
model, and bought by what the site orders it by (``vendor``, ``sku``). The
model is found by the site's own search of its CAD files (``modelSearch``,
``modelQuery``), asked for the code - in OCC's syntax with the ``modelFilter``
facets, or as it is (``modelSyntax: plain``) - and read with the ``model*``
parameters: where in the answer the results are, which field names a result
and how the product code and what it is ordered by are read from that name,
and either which field of a result is its file's URL and which its format, or,
for a result that is a product with several files (``modelFiles``), the same
of each of its files.

**A catalogue of thousands of products is a category tree, and it is kept in
the package of the catalogue** (``index``): the site's categories that have
products with 3D models, each such product in one of them only - the category
the site itself files it under - with what it is ordered by, its page, and its
model's files or formats. This plugin runs in this package, where a file of the
package that enriches it is not there to read, so that package publishes its
index and names it by URL (its repository's raw file), which is fetched and
kept for a day; a file in this package's directory is read too. ``python3
sap_commerce.py index <partcad.yaml> <repository> <file>`` writes it from OCC's
category tree and the model search; a site whose catalogue is not OCC's has a
script of its own, in its package. A child package is a category; listing one
costs no request at all, and neither does a search, which is answered from the
index. Naming a product asks the site, so
the files are always the site's own. Without an index the catalogue is flat:
it lists nothing, and names and finds any product code the model search knows.

A catalogue may be for some countries only (``countries``): to anybody else,
by the country PartCAD tells every plugin (``request["userInfo"]["country"]``),
it is empty, and says why.

**A product whose model PartCAD would not take as a part is left out**: one
whose model is two solids, or no solid, or faces that bound none - whatever
PartCAD's own judgement of a part ('wrapper_common.solid_problems') finds, or
more than the one solid a part is. The index says which, under ``refused``,
each with why and when it was found (``{"<code>": {"reason": ..., "checked":
...}}``); such a product is in no listing and no search, and naming it is
refused with that reason. ``tools/check_parts.py`` builds products with
PartCAD and adds the ones it refuses; ``python3 sap_commerce.py index`` keeps
the list of the index it rebuilds. Take a product out once its model is right.

**A product whose model is several bodies is an assembly**, where each of them
is one solid: its model read as a 'step' assembly, which makes a part per
component and per body, or an 'ifc' one with ``bodies: parts``, a part per
element and per body; and bought as one product by what the site orders it by
(``vendor``, ``sku``). The index says which, under ``assemblies``, each with
when it was found, the part that was built and how many parts it is;
``tools/check_parts.py`` reads a product refused for being several solids that
way and records it there when every part of it is one solid. Such a product is
listed, found and named as an assembly, and naming it as a part says so. An
older PartCAD reads a STEP model as its file structures it, a part per
component, each component whole, and an IFC one a part per element.

This script depends on nothing but PartCAD's 'plugin_models' toolkit.
"""

import base64
import concurrent.futures
import json
import os
import re
import sys
import unicodedata
import urllib.parse
from datetime import datetime, timezone

import plugin_models as pm

# When this plugin's answers stopped meaning what they meant before; see
# 'Site.VERSION'. Raise it with any change to what is answered.
#
# v1: a part per product code with a 3D model; the category tree from 'index'.
# v2: the products the index refuses are left out.
# v3: the products the index says are assemblies are served as assemblies.
# v4: a 'step' assembly says nothing of 'bodies', which only an 'ifc' one reads.
CACHE_VERSION = 4
# The shape of an index file, which a reader refuses when it is not this.
INDEX_FORMAT = 1
HOMEPAGE = "https://github.com/partcad/svc-commerce-sap"

# The parameters this plugin takes, beside the toolkit's 'formats' and 'source',
# and what each one is (the same words are in partcad.yaml).
PARAMETERS = {
    "api": "The OCC API of the base site: https://<host>/occ/v2/<base site>.",
    "name": "A short name for the catalogue: its cache directory, its User-Agent, its messages.",
    "title": "Whose catalogue it is, as a part's description says.",
    "storefront": "The site whose pages the products are on: a product's page is this and its OCC 'url'.",
    "vendor": "The vendor a part is bought from by its product code ('vendor', 'sku'); empty for none.",
    "packPattern": "A regular expression whose first group is how many come in one of a product code.",
    "countries": "The users' countries the catalogue is for, separated by spaces; empty for everybody.",
    "suppliers": "The providers every product is quoted at, separated by spaces.",
    "catalog": "The product catalog and its version, '<catalog>/<version>', that the category tree is read from.",
    "index": "What keeps the category tree, each product in one category: a file in this package, or the https URL "
    "of one an enrich in another package publishes. Without one the catalogue lists nothing.",
    "modelSearch": "The site's search of its 3D models: its URL, with {api} in it for the 'api'.",
    "modelSyntax": "How the model search is asked: 'occ' ('<text>:relevance:<facet>:<value>') or 'plain' (the text).",
    "modelFirstPage": "The number the model search gives its first page: 0 or 1.",
    "modelQuery": "What the model search is asked, 'name:value' separated by spaces, with {query} and {page} in it.",
    "modelPageSize": "How many results the model search answers a page with.",
    "modelResults": "Where in its answer the model search's results are, as a dotted path.",
    "modelPages": "Where in its answer the model search says how many pages there are, as a dotted path.",
    "modelName": "The field of a result that names it.",
    "modelCode": "A regular expression that reads the product code from that name: its group 'code', else its first; "
    "a group 'sku' is what the product is ordered by.",
    "modelFiles": "Where in a result its files are, as a dotted path, when a result is a product and not a file.",
    "modelUrl": "The field of a result, or of one of its files, that is the file's URL; a relative one is on the "
    "storefront's host.",
    "modelFormat": "The facet, and the field of a result or of one of its files, that is a file's format.",
    "modelFormats": "The formats PartCAD reads, as the model search calls them: 'ifc:IFC stl:STL'.",
    "modelFilter": "Fields that narrow the model search to 3D models, 'field:value ...': facets the search is asked "
    "for ('occ'), and fields every result has to hold, as a dotted path.",
    "modelScale": "What files of a format are scaled by to be the product's size: 'stl:25.4' for inches.",
}

# The most pages one model search is read from, and how many a product code is.
MAX_PAGES = 500
MODEL_PAGES = 3
# How many requests building an index makes at once.
INDEX_WORKERS = 8

NOW = datetime.now(timezone.utc)
# This script's directory: the package's, where the catalogs are.
HERE = os.path.dirname(os.path.abspath(globals().get("__file__") or "."))

if "request" not in globals():
    request = {"api": "caps"}


class Misconfigured(pm.SiteError):
    """A parameter that cannot be what it says."""


# A value in a 'with:' has no ',', ';' or '=' in it - a part's name is spelled
# with them - so a list is separated by blanks, and a pair by its first ':'.
def split_list(value):
    """'a b  c' as ['a', 'b', 'c']; a comma separates too, in a value that may have one."""
    return [item for item in re.split(r"[\s,]+", str(value or "")) if item]


def split_pairs(value, what):
    """'a:1 b:2' as [('a', '1'), ('b', '2')]."""
    pairs = []
    for item in split_list(value):
        key, colon, val = item.partition(":")
        if not colon or not key or not val:
            raise Misconfigured("sap-commerce: '%s' is 'name:value' pairs; '%s' is not one" % (what, item))
        pairs.append((key, val))
    return pairs


# The id of a product's best file of a format, for an index that names no files.
ANY = "*."


def holds(value, wanted):
    """Whether a field holds a value: is it, or is a list with it in it."""
    if isinstance(value, list):
        return any(str(item) == wanted for item in value)
    return value is not None and str(value) == wanted


def dig(value, path):
    """The value at a dotted 'path' in 'value'; None where there is none."""
    for step in [s for s in str(path or "").split(".") if s]:
        if isinstance(value, dict):
            value = value.get(step)
        elif isinstance(value, list) and step.isdigit() and int(step) < len(value):
            value = value[int(step)]
        else:
            return None
    return value


def country_of(request):
    """The user's country, as PartCAD tells every plugin: 'US', 'LV', ...; '' where it does not know it."""
    return str(((request or {}).get("userInfo") or {}).get("country") or "").strip().upper()


def slug_of(name):
    """A child package's name for a category: 'Face-Mount Hangers (Solid Sawn)' -> 'face-mount-hangers-solid-sawn'."""
    text = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "category"


def natural(code):
    """A product code as it sorts: LUS26 before LUS210."""
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", code)]


def model_numbers(name):
    """The model numbers a product's name holds: 'Brand\u00ae BRK\u2122 HEAVY Bracket' -> BRK, HEAVY.

    The whole name, without its marks and blanks, and every word of it that is
    capitals and digits - as 'HSUR/HSUL' is HSUR and HSUL, and 'MSSC-KW' MSSC.
    """
    text = re.sub(r"[\u00ae\u2122\u00a9]", "", str(name or ""))
    numbers = [re.sub(r"\s+", "", text)]
    for word in re.split(r"[\s/,()]+", text):
        for piece in [word] + word.split("-"):
            if re.match(r"^[A-Z][A-Z0-9.]+$", piece) and piece not in numbers:
                numbers.append(piece)
    return [number for number in numbers if number]


def begins(code, number):
    """Whether a model number begins a product code: HD begins HD2-S1.5, and does not begin HDE5."""
    return len(code) > len(number) and code.casefold().startswith(number.casefold()) and not code[len(number)].isalpha()


class Settings:
    """The plugin's parameters, read and checked."""

    def __init__(self, parameters):
        p = dict(parameters or {})
        self.api = str(p.get("api") or "").strip().rstrip("/")
        if self.api and not re.match(r"^https://[^/\s]+/\S+$", self.api):
            raise Misconfigured("sap-commerce: 'api' is https://<host>/occ/v2/<base site>, not '%s'" % self.api)
        self.name = str(p.get("name") or "sap-commerce").strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9-]{0,40}$", self.name):
            raise Misconfigured("sap-commerce: 'name' is letters, digits and dashes, not '%s'" % self.name)
        self.title = str(p.get("title") or "").strip() or "SAP Commerce"
        self.storefront = str(p.get("storefront") or "").strip().rstrip("/")
        self.vendor = str(p.get("vendor") or "").strip()
        pattern = str(p.get("packPattern") or "").strip()
        self.pack = self.regex(pattern, "packPattern") if pattern else None
        self.countries = frozenset(c.upper() for c in split_list(p.get("countries")))
        self.suppliers = split_list(p.get("suppliers"))
        catalog = str(p.get("catalog") or "").strip()
        self.catalog = tuple(catalog.split("/", 1)) if catalog else None
        if catalog and (len(self.catalog) != 2 or not all(self.catalog)):
            raise Misconfigured("sap-commerce: 'catalog' is '<catalog>/<version>', not '%s'" % catalog)
        self.index = str(p.get("index") or "").strip()
        self.model_search = str(p.get("modelSearch") or "").strip()
        self.syntax = str(p.get("modelSyntax") or "occ").strip().lower()
        if self.syntax not in ("occ", "plain"):
            raise Misconfigured("sap-commerce: 'modelSyntax' is 'occ' or 'plain', not '%s'" % self.syntax)
        try:
            self.first_page = int(p.get("modelFirstPage") or 0)
        except (TypeError, ValueError):
            raise Misconfigured("sap-commerce: 'modelFirstPage' is 0 or 1, not '%s'" % p.get("modelFirstPage"))
        self.model_query = split_pairs(p.get("modelQuery"), "modelQuery")
        if self.model_search and not any("{query}" in value for _, value in self.model_query):
            raise Misconfigured("sap-commerce: 'modelQuery' asks the model search for {query}")
        try:
            self.page_size = max(1, int(p.get("modelPageSize") or 10))
        except (TypeError, ValueError):
            raise Misconfigured("sap-commerce: 'modelPageSize' is a number, not '%s'" % p.get("modelPageSize"))
        self.results = str(p.get("modelResults") or "results").strip()
        self.pages = str(p.get("modelPages") or "pagination.numberOfPages").strip()
        self.model_name = str(p.get("modelName") or "name").strip()
        self.model_code = self.regex(str(p.get("modelCode") or r"^(.+)$"), "modelCode")
        if self.model_code.groups < 1:
            raise Misconfigured("sap-commerce: 'modelCode' reads the product code as its group 'code', or its first")
        self.model_files = str(p.get("modelFiles") or "").strip()
        self.model_url = str(p.get("modelUrl") or "url").strip()
        self.model_format = str(p.get("modelFormat") or "").strip()
        self.formats = {}
        for fmt, value in split_pairs(p.get("modelFormats"), "modelFormats"):
            name = pm.normalize_format(fmt)
            if name is None:
                raise Misconfigured(
                    "sap-commerce: '%s' in 'modelFormats' is not a format PartCAD reads (%s)"
                    % (fmt, ", ".join(pm.FORMAT_NAMES))
                )
            self.formats[name] = value
        self.filters = split_pairs(p.get("modelFilter"), "modelFilter")
        self.scale = {}
        for fmt, value in split_pairs(p.get("modelScale"), "modelScale"):
            try:
                self.scale[pm.normalize_format(fmt) or fmt] = float(value)
            except ValueError:
                raise Misconfigured("sap-commerce: '%s' in 'modelScale' is not a number" % value)

    @staticmethod
    def regex(pattern, what):
        try:
            return re.compile(pattern)
        except re.error as e:
            raise Misconfigured("sap-commerce: '%s' is not a regular expression: %s" % (what, e))

    def missing(self):
        """What is not set that a catalogue needs: the names of the parameters."""
        return [name for name, value in (("api", self.api), ("modelSearch", self.model_search)) if not value]

    def serves(self, country):
        return not self.countries or country in self.countries


def index_path(settings, base=None):
    """Where the index is: a file in this package's directory, which is this script's, or the https URL it is at."""
    if not settings.index:
        return None
    if settings.index.startswith("https://"):
        return settings.index
    if os.path.isabs(settings.index) or ".." in settings.index.replace("\\", "/").split("/"):
        raise Misconfigured(
            "sap-commerce: 'index' is a file in this package or an https URL, not '%s'" % settings.index
        )
    return os.path.join(base or HERE, settings.index)


def write_index(index, path):
    """Write an index - or any JSON object of the kind, such as a list of refused products - to 'path'.

    A line per field, and a line per entry of a field that is an object - a
    category, a part, a refused product - in the order product codes sort in:
    so that a rebuilt index, or one more product refused, is a diff to read.
    Every writer of an index writes it so (the 'index' command,
    tools/check_parts.py, and the scripts of catalogues not built from OCC).
    """
    keys = sorted(index)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{\n")
        for n, key in enumerate(keys):
            value, end = index[key], "," if n < len(keys) - 1 else ""
            if not isinstance(value, dict) or not value:
                f.write(" %s: %s%s\n" % (json.dumps(key), json.dumps(value, sort_keys=True, ensure_ascii=False), end))
                continue
            f.write(" %s: {\n" % json.dumps(key))
            entries = sorted(value.items(), key=lambda item: natural(item[0]))
            for m, (name, entry) in enumerate(entries):
                f.write(
                    "  %s: %s%s\n"
                    % (
                        json.dumps(name, ensure_ascii=False),
                        json.dumps(entry, sort_keys=True, ensure_ascii=False),
                        "," if m < len(entries) - 1 else "",
                    )
                )
            f.write(" }%s\n" % end)
        f.write("}\n")


def read_index(path):
    """The index at 'path', or None where there is none to read; raises Misconfigured for one that is wrong."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            index = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Misconfigured("sap-commerce: the index %s cannot be read: %s" % (path, e))
    if not isinstance(index, dict) or index.get("format") != INDEX_FORMAT:
        raise Misconfigured(
            "sap-commerce: %s is not an index of format %d; build it again with 'python3 sap_commerce.py index'"
            % (path, INDEX_FORMAT)
        )
    return index


class Catalogue(pm.Site):
    """A SAP Commerce site's products with 3D models, as PartCAD is answered."""

    VERSION = CACHE_VERSION
    HOMEPAGE = HOMEPAGE

    def __init__(self, request=None, settings=None, index_dir=None):
        request = request or {}
        self.settings = settings or Settings(request.get("parameters"))
        s = self.settings
        self.NAME = s.name
        self.TITLE = s.title
        self.URL = s.storefront or None
        self.DESC = "%s's products with 3D models, from %s" % (s.title, s.storefront or s.api or "SAP Commerce")
        super().__init__(request)
        self._index_dir = index_dir
        self._index = False
        self._where = None

    # -- the index --

    def index(self):
        """The category tree, or None: a file in this package, or, for an enrich in another package, its URL.

        An enrich's plugin runs in the package that declares the plugin, and a
        file in the package that enriches it is not there to read: such a
        package names its index by the URL it is published at (its repository's
        raw file), which is fetched and kept for a day.
        """
        if self._index is False:
            path = index_path(self.settings, self._index_dir)
            if path and path.startswith("https://"):
                self._index = self.fetched_index(path)
            else:
                self._index = read_index(path) if path else None
            if path and self._index is None:
                pm.warn("%s: there is no index %s; the catalogue lists nothing" % (self.NAME, path))
        return self._index

    def fetched_index(self, url):
        """The index at 'url', or None where there is none."""
        try:
            index = self.http.json(
                url,
                "the index of %s's catalogue" % self.TITLE,
                ttl=pm.DAY,
                valid=lambda value: isinstance(value, dict) and value.get("format") == INDEX_FORMAT,
            )
        except pm.NotFound:
            return None
        if not isinstance(index, dict) or index.get("format") != INDEX_FORMAT:
            raise Misconfigured("sap-commerce: %s is not an index of format %d" % (url, INDEX_FORMAT))
        return index

    def refused(self):
        """{product code: why its model is not a part}, from the index's 'refused'."""
        found = {}
        for code, entry in ((self.index() or {}).get("refused") or {}).items():
            reason = entry.get("reason") if isinstance(entry, dict) else entry
            found[code] = str(reason or "PartCAD does not take its model as a part")
        return found

    def unrefused(self, codes):
        """'codes' without the ones the index refuses."""
        refused = self.refused()
        return [code for code in codes if code not in refused]

    def assemblies(self):
        """{product code: what the index says of it as an assembly}, from the index's 'assemblies'."""
        refused = self.refused()
        found = (self.index() or {}).get("assemblies") or {}
        return {code: entry if isinstance(entry, dict) else {} for code, entry in found.items() if code not in refused}

    def of_kind(self, codes, kind):
        """'codes' that are served as 'kind': 'assembly' those the index says are, 'part' the others not refused."""
        assemblies = self.assemblies()
        if kind == "assembly":
            return [code for code in codes if code in assemblies]
        return [code for code in self.unrefused(codes) if code not in assemblies]

    def where(self):
        """{product code: the child package it is listed in}, from the index."""
        if self._where is None:
            packages = (self.index() or {}).get("packages") or {}
            self._where = {code: path for path, entry in packages.items() for code in entry.get("parts") or []}
        return self._where

    def package(self, subfolder):
        """The index's entry of a child package: {'name', 'children', 'parts', ...}."""
        index = self.index()
        if not subfolder:
            return (index or {}).get("packages", {}).get("") or {"children": [], "parts": []}
        found = (index or {}).get("packages", {}).get(subfolder)
        if found is None:
            raise pm.NotFound("%s: the catalogue has no category '%s'" % (self.NAME, subfolder))
        return found

    # -- asking the site --

    def query(self, text="", facets=()):
        """What the model search is asked: OCC's '<text>:relevance:<facet>:<value>...', or the text."""
        if self.settings.syntax == "plain":
            return text
        return "%s:relevance%s" % (text, "".join(":%s:%s" % facet for facet in facets))

    def models_page(self, query, number):
        s = self.settings
        asked = [
            (name, value.replace("{query}", query).replace("{page}", str(number + s.first_page)))
            for name, value in s.model_query
        ]
        base = s.model_search.replace("{api}", s.api)
        url = base + ("&" if "?" in base else "?") + urllib.parse.urlencode(asked, quote_via=urllib.parse.quote)
        what = "%s's model search, asked '%s'%s" % (s.title, query, " (page %d)" % (number + 1) if number else "")
        answer = self.http.json(url, what, valid=lambda value: isinstance(dig(value, s.results), list))
        results = dig(answer, s.results)
        if not isinstance(results, list):
            raise pm.SiteError("%s: %s did not answer with results at '%s'" % (self.NAME, what, s.results))
        try:
            pages = int(dig(answer, s.pages) or 1)
        except (TypeError, ValueError):
            pages = 1
        return results, pages

    def models_found(self, query, max_pages=MAX_PAGES):
        """Every result the model search answers 'query' with, in its order, from at most 'max_pages' pages."""
        results, pages = self.models_page(query, 0)
        results = list(results)
        if pages > max_pages and max_pages == MAX_PAGES:
            pm.warn("%s: the model search answers '%s' with %d pages; read %d" % (self.NAME, query, pages, max_pages))
        pages = min(pages, max_pages)
        if pages > 1:
            with concurrent.futures.ThreadPoolExecutor(max_workers=pm.WORKERS) as pool:
                for found, _ in pool.map(lambda number: self.models_page(query, number), range(1, pages)):
                    results.extend(found)
        return results

    def named(self, result):
        """(product code, what it is ordered by) a result is the 3D model of; (None, None) for any other."""
        s = self.settings
        if not isinstance(result, dict) or not all(holds(dig(result, f), v) for f, v in s.filters):
            return None, None
        match = s.model_code.search(str(dig(result, s.model_name) or ""))
        if not match:
            return None, None
        groups = match.groupdict()
        code = str(groups.get("code") or match.group(1) or "").strip()
        if not code or not self.valid_id(code):
            return None, None
        return code, str(groups.get("sku") or "").strip() or None

    def code_of(self, result):
        """The product code a result is the 3D model of; None for any other."""
        return self.named(result)[0]

    def files_of(self, result):
        """The pm.Files of a result in a format PartCAD reads: the result itself, or the files it lists."""
        s = self.settings
        entries = [result]
        if s.model_files:
            entries = dig(result, s.model_files)
            if isinstance(entries, str):
                try:
                    entries = json.loads(entries)
                except ValueError:
                    entries = []
            entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
        files = []
        for entry in entries:
            url = dig(entry, s.model_url)
            if not isinstance(url, str) or not url:
                continue
            if not url.startswith("https://"):
                if not url.startswith("/") or not s.storefront:
                    continue
                url = urllib.parse.urljoin(s.storefront, url)
            name = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1])
            fmt = pm.format_of(name)
            stated = dig(entry, s.model_format) if s.model_format else None
            if fmt not in s.formats or (stated is not None and str(stated).upper() != s.formats[fmt].upper()):
                continue
            files.append(pm.File(name, name, url=url))
        return files

    def file_of(self, result):
        """The first pm.File of a result; None for a result with none."""
        files = self.files_of(result)
        return files[0] if files else None

    def product(self, code):
        """What the site says of a product code, or None where it says nothing."""
        url = "%s/products/%s?fields=FULL" % (self.settings.api, urllib.parse.quote(code, safe=""))
        try:
            answer = self.http.json(url, "%s's product %s" % (self.settings.title, code))
        except pm.SiteError:
            return None
        return answer if isinstance(answer, dict) and answer.get("code") else None

    def page_of(self, url):
        """A product's page, from its OCC 'url'."""
        if isinstance(url, str) and url.startswith("/") and self.settings.storefront:
            return self.settings.storefront + url
        return self.settings.storefront or None

    # -- what a site implements --

    def valid_id(self, model_id):
        # A product code may hold a single space ('TTF4.2X35 PH2'), but
        # nothing else that is blank, and nothing a part's name reserves.
        return (
            bool(model_id)
            and len(model_id) <= 80
            and model_id == model_id.strip()
            and "  " not in model_id
            and not any(c in "\t\r\n\v\f" or c in pm.RESERVED_IN_NAMES for c in model_id)
        )

    def model(self, model_id):
        code = (model_id or "").strip()
        refused = self.refused()
        why = refused.get(code) or next((r for c, r in refused.items() if c.casefold() == code.casefold()), None)
        if why is not None:
            raise pm.NotFound(
                "%s: %s %s is left out of the catalogue: %s" % (self.NAME, self.settings.title, model_id, why)
            )
        query = self.query(code, self.settings.filters)
        found = [r for r in self.models_found(query, max_pages=MODEL_PAGES) if (self.code_of(r) or "") == code]
        if not found:
            found = [
                r
                for r in self.models_found(query, max_pages=MODEL_PAGES)
                if (self.code_of(r) or "").casefold() == code.casefold()
            ]
        if not found:
            raise pm.NotFound("%s: %s has no 3D model of '%s'" % (self.NAME, self.settings.title, model_id))
        code, sku = self.named(found[0])
        files = []
        for result in found:
            for file in self.files_of(result):
                if all(f.id != file.id for f in files):
                    files.append(file)
        known = ((self.index() or {}).get("parts") or {}).get(code)
        if known is not None:
            product = ((self.index() or {}).get("products") or {}).get(known.get("product")) or {}
            title, url = known.get("title"), known.get("page") or product.get("url")
            sku = known.get("sku") or sku
        else:
            product = self.product(code) or {}
            title = product.get("descriptionShorts") or product.get("summary") or product.get("name")
            url = product.get("url")
        return self.model_from(code, title, url, files, sku)

    def model_from(self, code, title, url, files, sku=None):
        model = pm.Model(
            code,
            title="%s %s%s" % (self.TITLE, code, " - %s" % title if title and title != code else ""),
            url=self.page_of(url),
            files=files,
        )
        model.sku = sku or code
        return model

    def download(self, model, file):
        return self.http.download(file.extra["url"], "%s of %s" % (file.name, model.id))

    def search(self, text, limit):
        query = self.query(text, self.settings.filters + self.format_facets())
        by_code, skus = {}, {}
        for result in self.models_found(query, max_pages=-(-limit // self.settings.page_size)):
            (code, sku), files = self.named(result), self.files_of(result)
            if code and files:
                by_code.setdefault(code, []).extend(f for f in files if f.id not in {g.id for g in by_code[code]})
                skus.setdefault(code, sku)
        return [self.model_from(code, None, None, files, skus.get(code)) for code, files in by_code.items()]

    # -- what PartCAD is answered --

    def scale_of(self, file):
        return self.settings.scale.get(file.format, 1)

    def part_config(self, model, file):
        config = super().part_config(model, file)
        config["desc"] = "%s: its 3D model, %s%s." % (
            model.title or "%s %s" % (self.TITLE, model.id),
            file.name,
            ", drawn at %g times its numbers" % self.scale_of(file) if self.scale_of(file) != 1 else "",
        )
        if self.scale_of(file) != 1:
            config["scale"] = self.scale_of(file)
        if self.settings.vendor:
            # Bought by the product code, at a supplier of the catalogue's or at
            # any store that sells it as an alias of this part.
            config["vendor"] = self.settings.vendor
            config["sku"] = getattr(model, "sku", None) or model.id
            match = self.settings.pack.search(model.id) if self.settings.pack else None
            if match and match.group(1) and match.group(1).isdigit() and int(match.group(1)) > 1:
                config["count_per_sku"] = int(match.group(1))
        return config

    def format_facets(self):
        """The facet a listing or a search asks for: the first of the plugin's 'formats' the site has."""
        formats, source = self.preferences()
        if source == "preview":
            raise pm.NotFound("%s: %s has no simplified models ('source: preview')" % (self.NAME, self.TITLE))
        fmt = next((f for f in formats if f in self.settings.formats), None)
        if fmt is None:
            raise pm.SiteError(
                "%s: %s's 3D models are %s; 'formats' asks for none of them"
                % (self.NAME, self.TITLE, ", ".join(sorted(self.settings.formats)))
            )
        return [(self.settings.model_format, self.settings.formats[fmt])] if self.settings.model_format else []

    def indexed(self, codes, kind="part"):
        """{product code: config} for codes of the index of 'kind': a part, or an assembly, per code."""
        index = self.index() or {}
        parts, products = index.get("parts") or {}, index.get("products") or {}
        found = {}
        for code in self.of_kind(codes, kind):
            known = parts.get(code)
            if not known:
                continue
            files = [pm.File(name, name) for name in known.get("files") or []]
            if not files:
                # An index that keeps only which formats a product has: its
                # best file of each, which naming it asks the site for.
                formats = known.get("formats") or list(self.settings.formats)[:1]
                files = [pm.File(ANY + fmt, "%s.%s" % (code, fmt)) for fmt in formats]
            files = [f for f in files if f.format in self.settings.formats]
            url = known.get("page") or (products.get(known.get("product")) or {}).get("url")
            model = self.model_from(code, known.get("title"), url, files, known.get("sku"))
            try:
                if kind == "assembly":
                    config = self.assembly_config(model, self.choose(model))
                    if config is not None:
                        found[code] = config
                else:
                    found[code] = self.part_config(model, self.choose(model))
            except pm.SiteError:
                continue
        return found

    # The part types whose file an assembly type of the same name reads as an
    # assembly, a part per component and per body: a 'step' one always, an
    # 'ifc' one where it says 'bodies: parts' (BODIES_TYPES).
    ASSEMBLY_TYPES = ("step", "ifc")
    BODIES_TYPES = ("ifc",)
    # What of a part's declaration an assembly's has too.
    ASSEMBLY_KEYS = ("type", "path", "desc", "url", "vendor", "sku", "count_per_sku")

    def assembly_config(self, model, file):
        """The declaration of the assembly a product is, from its model's 'file'; None where no assembly reads it."""
        config = self.part_config(model, file)
        if config.get("type") not in self.ASSEMBLY_TYPES or "scale" in config:
            return None
        assembly = {key: config[key] for key in self.ASSEMBLY_KEYS if key in config}
        if config["type"] in self.BODIES_TYPES:
            assembly["bodies"] = "parts"
        components = self.assemblies().get(model.id, {}).get("components")
        assembly["desc"] = "%s: its 3D model, %s, as an assembly%s." % (
            model.title or "%s %s" % (self.TITLE, model.id),
            file.name,
            " of %d parts" % components if components else "",
        )
        return assembly

    def resolve_assembly(self, name, parameters):
        """The declaration of the assembly 'name' is; NotFound for a product that is no assembly."""
        code = (name or "").strip()
        if parameters:
            raise pm.SiteError("%s: an assembly of the catalogue takes no parameters, not %s" % (self.NAME, parameters))
        if code not in self.assemblies():
            raise pm.NotFound("%s: %s %s is no assembly" % (self.NAME, self.settings.title, name))
        model = self.model(code)
        config = self.assembly_config(model, self.choose(model))
        if config is None:
            raise pm.NotFound("%s: no file of %s %s is read as an assembly" % (self.NAME, self.settings.title, name))
        return config

    def file(self, path):
        """The base64 content of 'files/<path>': a file of the model, or its best of a format the index named."""
        quoted, _, rest = path.partition("/")
        token, _, _ = rest.partition("/")
        for fmt in self.settings.formats:
            if pm.file_token(ANY + fmt) == token:
                model = self.model(urllib.parse.unquote(quoted))
                chosen = self.choose(model, wanted_format=fmt, wanted_source="original")
                return base64.b64encode(self.download(model, chosen)).decode("ascii")
        return super().file(path)

    def find_in(self, text, limit, subfolder, kind="part"):
        """A search answered: from the index when there is one, else by the site's model search."""
        index = self.index()
        if index is None:
            return self.find(text, limit) if kind == "part" else {}
        served = set(self.of_kind(list(index.get("parts") or {}), kind))
        wanted = text.casefold()
        words = wanted.split()
        prefix = subfolder + "/" if subfolder else ""
        hits = []
        for code, known in (index.get("parts") or {}).items():
            if code not in served:
                continue
            where = self.where().get(code, "")
            if subfolder and where != subfolder and not where.startswith(prefix):
                continue
            folded = code.casefold()
            title = str(known.get("title") or "").casefold()
            if wanted in folded:
                rank = (folded != wanted, not folded.startswith(wanted), len(folded))
            elif all(word in folded or word in title for word in words):
                rank = (True, True, 1000 + len(folded))
            else:
                continue
            hits.append((rank, natural(code), code))
        return self.indexed([code for _, _, code in sorted(hits)][:limit], kind)

    def meta_of(self, subfolder):
        kinds = ["part", "assembly"] if self.assemblies() else ["part"]
        meta = {
            "manufacturable": False,
            "objectKinds": kinds,
            "searchKinds": kinds,
            # A search here answers for every package below: it is one search
            # of the catalogue, which a category only narrows.
            "searchScope": "tree",
            "instanceKinds": ["part"],
            "suppliers": {name: {} for name in self.settings.suppliers},
        }
        entry = self.package(subfolder)
        if not subfolder:
            children = entry.get("children") or []
            meta["desc"] = self.DESC + (
                ": a part per product code, built from its 3D model. Categories: %s." % ", ".join(children)
                if children
                else ": a part per product code, built from its 3D model, named or found."
            )
            if self.URL:
                meta["url"] = self.URL
        else:
            meta["desc"] = "%s's '%s': %d products with 3D models%s." % (
                self.TITLE,
                entry.get("name") or subfolder,
                len(self.of_kind(entry.get("parts") or [], "part"))
                + len(self.of_kind(entry.get("parts") or [], "assembly")),
                ", in %d categories below" % len(entry.get("children") or []) if entry.get("children") else "",
            )
            page = self.page_of(entry.get("url"))
            if page:
                meta["url"] = page
        return meta

    def get(self, key):
        query = self.request.get("query") if self.request.get("key") == key else None
        if not isinstance(query, dict) or "what" not in query:
            query = pm.query_of(key)
        subfolder = str(query.get("subfolder") or "").strip("/")
        what = query["what"]
        if what == "meta":
            return self.meta_of(subfolder)
        if what == "deps":
            return list(self.package(subfolder).get("children") or [])
        kind = query.get("kind")
        if what == "search":
            if kind not in ("part", "assembly") or not (query.get("text") or "").strip():
                return {}
            limit = min(query.get("limit") or pm.DEFAULT_LIMIT, pm.MAX_LIMIT)
            return self.find_in(query["text"].strip(), limit, subfolder, kind)
        if what == "objects":
            if kind not in ("part", "assembly"):
                return {}
            return self.indexed(self.package(subfolder).get("parts") or [], kind)
        if what == "object":
            name, parameters = str(query.get("name") or ""), dict(query.get("parameters") or {})
            if kind == "assembly":
                return self.resolve_assembly(name, parameters)
            if kind != "part":
                return None
            if name.strip() in self.assemblies():
                raise pm.NotFound(
                    "%s: %s %s is an assembly - its model is several bodies, each one solid: name it as one"
                    % (self.NAME, self.settings.title, name)
                )
            return self.resolve(name, parameters)
        if what == "file":
            return self.file(query.get("path") or "")
        return None

    # -- building the index --

    def tree(self):
        """The site's category tree: [{'id', 'name', 'children': [...]}, ...]."""
        s = self.settings
        if not s.catalog:
            raise Misconfigured("%s: an index is built from a category tree; set 'catalog'" % self.NAME)
        url = "%s/catalogs/%s/%s?fields=DEFAULT" % (s.api, *(urllib.parse.quote(part, safe="") for part in s.catalog))
        answer = self.http.json(url, "%s's catalog %s" % (s.title, "/".join(s.catalog)))

        def node(category):
            return {
                "id": str(category.get("id") or ""),
                "name": str(category.get("name") or category.get("id") or ""),
                "children": [node(c) for c in category.get("subcategories") or [] if isinstance(c, dict)],
            }

        return [node(c) for c in (answer or {}).get("categories") or [] if isinstance(c, dict)]

    def placed(self, code):
        """(the product code's base product, its OCC data) by the site's own answer; (None, None) where none."""
        s = self.settings
        fields = "code,name,url,baseProduct,summary,descriptionShorts"
        url = "%s/products/%s?fields=%s" % (s.api, urllib.parse.quote(code, safe=""), fields)
        try:
            answer = self.http.json(url, "%s's product %s" % (s.title, code), ttl=7 * pm.DAY)
        except pm.SiteError:
            answer = None
        if isinstance(answer, dict) and answer.get("url"):
            return answer.get("baseProduct") or answer.get("code"), answer
        # A product the site files under another code (a code with a dot in it,
        # under one without), or a model of one size of a product the site
        # sells as one (HD2-S1.5 of HD, BRK300 of 'Brand BRK HEAVY Bracket'): the product
        # the site's search finds whose name has a model number that begins
        # the code - asked for the code, then for the letters it begins with.
        best, length = None, 0
        stem = re.match(r"^[A-Za-z]{2,}", code)
        for text in dict.fromkeys([code] + ([stem.group(0)] if stem else [])):
            url = "%s/products/search?%s" % (
                s.api,
                urllib.parse.urlencode(
                    {"query": text + ":relevance", "pageSize": "20", "fields": "products(%s)" % fields}
                ),
            )
            try:
                found = self.http.json(url, "%s's products named '%s'" % (s.title, text), ttl=7 * pm.DAY)
            except pm.SiteError:
                continue
            for product in (found or {}).get("products") or []:
                if not isinstance(product, dict) or not str(product.get("url") or "").startswith("/"):
                    continue
                for token in model_numbers(product.get("name")):
                    if token.casefold() == code.casefold():
                        return product.get("code"), product
                    if len(token) > length and begins(code, token):
                        best, length = product, len(token)
            if best is not None:
                break
        return (best.get("code"), best) if best else (None, None)

    def build_index(self, log=print):
        """The index of the site as it is now: {'format', 'packages', 'parts', 'products', ...}."""
        s = self.settings
        tree = self.tree()
        log("%s: %d top categories" % (self.NAME, len(tree)))
        files = {}
        for fmt, value in s.formats.items():
            facets = list(s.filters) + ([(s.model_format, value)] if s.model_format else [])
            results = self.models_found(self.query("", facets), max_pages=100000)
            for result in results:
                code, file = self.code_of(result), self.file_of(result)
                if code and file and file.name not in files.setdefault(code, []):
                    files[code].append(file.name)
            log("%s: %d %s models, %d product codes so far" % (self.NAME, len(results), fmt, len(files)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=INDEX_WORKERS) as pool:
            placements = dict(zip(files, pool.map(self.placed, list(files))))
        by_id = {}

        def walk(nodes):
            for n in nodes:
                by_id[n["id"].casefold()] = n
                walk(n["children"])

        walk(tree)
        parts, products, unplaced = {}, {}, []
        for code in sorted(files, key=natural):
            base, product = placements[code]
            category = None
            if product:
                head = str(product.get("url") or "").strip("/").split("/", 1)[0]
                category = by_id.get(urllib.parse.unquote(head).casefold())
                if base not in products:
                    # The base product's page: a variant's has '#<variant>' after it.
                    page = str(product.get("url") or "").split("#", 1)[0] or None
                    products[base] = {"name": product.get("name") or base, "url": page}
            if category is None:
                unplaced.append(code)
            title = (product or {}).get("descriptionShorts") or (product or {}).get("summary")
            parts[code] = {
                "title": str(title or "").strip() or None,
                "files": sorted(files[code], key=lambda name: pm.FORMAT_NAMES.index(pm.format_of(name))),
                "product": base,
                "category": category["id"] if category else None,
            }
        log("%s: %d product codes, %d in no category" % (self.NAME, len(parts), len(unplaced)))
        return self.packaged(tree, parts, products)

    def packaged(self, tree, parts, products):
        """The index: the tree's categories that have parts in them, as child packages, each part in one."""
        in_category = {}
        for code, part in parts.items():
            in_category.setdefault(part["category"], []).append(code)
        packages = {"": {"children": [], "parts": []}}

        def count(n):
            return len(in_category.get(n["id"], [])) + sum(count(c) for c in n["children"])

        def add(n, parent):
            if not count(n):
                return
            taken = set(packages[parent]["children"])
            slug = slug_of(n["name"])
            while slug in taken:
                slug += "-" + slug_of(n["id"])[-8:] if not slug.endswith(slug_of(n["id"])[-8:]) else "-x"
            path = parent + "/" + slug if parent else slug
            packages[parent]["children"].append(slug)
            codes = sorted(in_category.get(n["id"], []), key=natural)
            packages[path] = {"name": n["name"], "id": n["id"], "children": [], "parts": codes}
            category_url = "/%s/category" % n["id"].lower()
            packages[path]["url"] = category_url
            for child in n["children"]:
                add(child, path)

        for n in tree:
            add(n, "")
        loose = sorted(in_category.get(None, []), key=natural)
        if loose:
            packages[""]["children"].append("other")
            packages["other"] = {"name": "Products in no category", "children": [], "parts": loose}
        for part in parts.values():
            del part["category"]
            if part["title"] is None:
                del part["title"]
        return {
            "format": INDEX_FORMAT,
            "api": self.settings.api,
            "built": NOW.strftime("%Y-%m-%d"),
            "packages": packages,
            "parts": parts,
            "products": products,
        }


class Elsewhere(Catalogue):
    """The catalogue to a user in none of its countries: nothing, and why."""

    def why(self):
        country = country_of(self.request)
        where = (
            "PartCAD says you are in '%s'" % country
            if country
            else "PartCAD does not know which country you are in: set 'country' in ~/.partcad/config.yaml"
        )
        return "%s's catalogue is for users in %s; %s." % (
            self.TITLE,
            ", ".join(sorted(self.settings.countries)),
            where,
        )

    def get(self, key):
        query = self.request.get("query") if self.request.get("key") == key else None
        if not isinstance(query, dict) or "what" not in query:
            query = pm.query_of(key.rsplit("/", 1)[-1] if key.endswith(("/meta", "/deps")) else key)
        what = query["what"]
        if what == "meta":
            return {"desc": self.why(), "manufacturable": False, "objectKinds": []}
        if what == "deps":
            return []
        if what in ("objects", "search"):
            return {}
        if what in ("object", "file"):
            raise pm.NotFound("%s: %s" % (self.NAME, self.why()))
        return None


class Unconfigured(Elsewhere):
    """The plugin as it is declared, before an 'enrich' gives it a site."""

    def why(self):
        return (
            "this is the catalogue of no site until it is enriched: declare an 'enrich' of it that sets %s "
            "(see sap_commerce.py)" % ", ".join("'%s'" % name for name in self.settings.missing())
        )


class Broken(pm.Site):
    """A catalogue whose parameters cannot be what they say: every answer is why."""

    NAME = "sap-commerce"

    def __init__(self, request, error):
        super().__init__(request)
        self.error = error

    def get(self, key):
        raise self.error


def catalogue_for(request):
    """The catalogue the request is answered by."""
    try:
        settings = Settings((request or {}).get("parameters"))
    except Misconfigured as e:
        return Broken(request, e)
    if settings.missing():
        return Unconfigured(request, settings)
    if not settings.serves(country_of(request)):
        return Elsewhere(request, settings)
    return Catalogue(request, settings)


def parameters_from(config_path, repository):
    """The parameters of 'repository' in a partcad.yaml: its declared defaults, and an enrich's 'with'.

    An enrich of this package's 'sap_commerce' from another package takes the
    defaults declared here.
    """
    import yaml

    def repositories(path):
        with open(path, "r", encoding="utf-8") as f:
            return (yaml.safe_load(f) or {}).get("repositories") or {}

    declared = repositories(config_path).get(repository)
    if not isinstance(declared, dict):
        raise SystemExit("%s declares no repository '%s'" % (config_path, repository))
    given = dict(declared.get("with") or {})
    if declared.get("type") == "enrich":
        source = str(declared.get("source") or "")
        package, _, name = source.rpartition(":")
        if package:
            declared = repositories(os.path.join(HERE, "partcad.yaml")).get(name) or {}
        else:
            declared = repositories(config_path).get(source) or {}
    values = {name: (d or {}).get("default") for name, d in (declared.get("parameters") or {}).items()}
    values.update(given)
    return {name: value for name, value in values.items() if value is not None}


def main(argv):
    """python3 sap_commerce.py index <partcad.yaml> <repository> [<file>]: write the repository's index.

    To its 'index' in this package, or to <file> - for an index another package
    publishes at a URL, the file in that package's checkout.
    """
    if len(argv) not in (4, 5) or argv[1] != "index":
        print(main.__doc__, file=sys.stderr)
        return 2
    config_path, repository = argv[2], argv[3]
    settings = Settings(parameters_from(config_path, repository))
    if settings.missing() or not settings.index:
        print("%s: '%s' sets no %s" % (config_path, repository, ", ".join(settings.missing() or ["index"])))
        return 2
    path = argv[4] if len(argv) == 5 else index_path(settings, HERE)
    if path.startswith("https://"):
        print("%s: its index is at %s; name the file to write it to" % (repository, path), file=sys.stderr)
        return 2
    catalogue = Catalogue({"parameters": {}}, settings, index_dir=HERE)
    index = catalogue.build_index(log=lambda line: print(line, file=sys.stderr))
    # What was found not to be a part is still not one: the list is kept.
    try:
        previous = read_index(path) or {}
    except Misconfigured:
        previous = {}
    for key, what in (("refused", "refused products"), ("assemblies", "products served as assemblies")):
        if previous.get(key):
            index[key] = previous[key]
            print("%s: %d %s kept" % (path, len(index[key]), what), file=sys.stderr)
    write_index(index, path)
    print("%s: %d categories, %d parts" % (path, len(index["packages"]) - 1, len(index["parts"])), file=sys.stderr)
    return 0


if __name__ == "get":
    # What went wrong, PartCAD's wrapper reads from 'pm.refusal()'.
    output = {"result": pm.serve(catalogue_for(request), request["key"])}
elif __name__ == "caps":
    output = {}
elif __name__ == "__main__":
    sys.exit(main(sys.argv))
