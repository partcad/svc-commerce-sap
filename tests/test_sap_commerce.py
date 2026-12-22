#
# svc-commerce-sap, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests of sap_commerce.py, the SAP Commerce catalogue, against sites made up for them.

Two kinds of site, as a catalogue's enrich describes it: one whose CAD search
is asked in OCC's syntax and answers a file per result ('occ'), and one whose
search is asked for the text and answers a product per result, listing its
files ('plain'). Both are fakes of an example manufacturer, so nothing is asked
of anybody. The tests of a real catalogue are in the package that enriches
this one.
"""

import base64
import json
import pathlib
import runpy
import urllib.parse

import plugin_models as pm
import pytest

PACKAGE = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = PACKAGE / "sap_commerce.py"
API = "https://api.example.com/occ/v2/shop"
FILES = "https://assets.example.com/cad"
INDEX_URL = "https://raw.githubusercontent.com/example/maker/main/catalogs/index.json"

# The parameters an enrich gives the plugin, for the 'occ' site.
OCC = {
    "api": API,
    "name": "maker",
    "title": "Maker",
    "storefront": "https://www.example.com",
    "vendor": "maker",
    "packPattern": r"-B(\d+)$",
    "countries": "US CA",
    "suppliers": "//pub/svc/commerce/store:store",
    "catalog": "makerCatalog/Online",
    "index": INDEX_URL,
    "modelSearch": "{api}/cadSearch",
    "modelQuery": "q:{query} page:{page} format:json",
    "modelPageSize": 10,
    "modelResults": "data.results",
    "modelPages": "data.pagination.pages",
    "modelName": "title",
    "modelCode": r"^(.+?) 3D Model$",
    "modelUrl": "url",
    "modelFormat": "fileType",
    "modelFormats": "step:STEP stl:STL",
    "modelFilter": "dimension:3D",
    "modelScale": "stl:25.4",
}


def result(code, fmt, dimension="3D", title=None):
    return {
        "title": title or "%s 3D Model" % code,
        "dimension": dimension,
        "fileType": fmt,
        "url": "%s/%s/%s.%s?download=1" % (FILES, code.lower(), code.replace(" ", "_"), fmt.lower()),
    }


RESULTS = [
    result("BRK100", "STEP"),
    result("BRK100", "STL"),
    result("BRK200", "STEP"),
    result("HD2-S1.5", "STEP"),
    result("HD4-S1.5", "STEP"),
    result("P2.5A", "STEP"),
    result("PIN12-B50", "STEP"),
    result("ODD9", "STL"),
    result("BRK100", "DWG", dimension="2D", title="BRK100 Plan View"),
    result("NOTHING", "STEP", title="A picture of everything"),
]

PRODUCTS = {
    "BRK100": {
        "code": "BRK100",
        "baseProduct": "BRK_Bracket",
        "url": "/anglebrackets_brackets/brk_bracket/p/brk#brk100",
        "descriptionShorts": "BRK Angle Bracket, 100 mm",
    },
    "BRK200": {
        "code": "BRK200",
        "baseProduct": "BRK_Bracket",
        "url": "/anglebrackets_brackets/brk_bracket/p/brk#brk200",
        "descriptionShorts": "BRK Angle Bracket, 200 mm",
    },
    "PIN12-B50": {
        "code": "PIN12-B50",
        "baseProduct": "PIN_Pin",
        "url": "/pins_fasteners_elsewhere/pin_pin/p/pin",
        "descriptionShorts": "PIN 12 mm, box of 50",
    },
}

# What the product search finds: base products by their names.
SEARCHABLE = [
    {"code": "P25A_Plate", "name": "P2.5A", "url": "/plates_brackets/p25a_plate/p/p25a", "summary": "Plate"},
    {"code": "HD_Holdown", "name": "HD", "url": "/holdowns_brackets/hd_holdown/p/hd"},
    {"code": "HDE_Holdown", "name": "HDE™", "url": "/holdowns_brackets/hde_holdown/p/hde"},
]


def category(id, name, *children):
    return {"id": id, "name": name, "subcategories": list(children)}


TREE = {
    "categories": [
        category(
            "Brackets",
            "Brackets & Plates",
            category("AngleBrackets_Brackets", "Angle Brackets"),
            category("Holdowns_Brackets", "Holdowns"),
            category("Plates_Brackets", "Plates®"),
            category("Empty_Brackets", "Nothing Here"),
        ),
        category("Fasteners", "Fasteners", category("Screws_Fasteners", "Screws")),
    ]
}


class FakeSite:
    def __init__(self):
        self.results = list(RESULTS)
        self.requested = []
        self.user_agents = set()
        self.files = {}

    @staticmethod
    def json(status, value):
        return pm.Response(status, {"Content-Type": "application/json"}, json.dumps(value).encode("utf-8"), "")

    def request(self, http, url, headers=None, data=None, method=None, timeout=60):
        self.requested.append(url)
        self.user_agents.add(http.user_agent)
        if url in self.files:
            return pm.Response(200, {}, self.files[url], url)
        parts = urllib.parse.urlsplit(url)
        params = dict(urllib.parse.parse_qsl(parts.query))
        if url.startswith(FILES):
            return pm.Response(200, {}, b"ISO-10303-21; " + parts.path.encode(), url)
        path = parts.path[len("/occ/v2/shop") :]
        if path == "/cadSearch":
            text, _, facets = params["q"].partition(":relevance")
            pairs = list(zip(facets.strip(":").split(":")[0::2], facets.strip(":").split(":")[1::2]))
            found = [
                r
                for r in self.results
                if text.casefold() in r["title"].casefold() and all(r.get(f) == v for f, v in pairs)
            ]
            page = int(params["page"])
            body = {"results": found[page * 10 : page * 10 + 10], "pagination": {"pages": max(1, -(-len(found) // 10))}}
            return self.json(200, {"data": body})
        if path == "/products/search":
            text = params["query"].partition(":")[0].casefold()
            found = [p for p in SEARCHABLE if p["name"].casefold().rstrip("™") in text]
            return self.json(200, {"products": found})
        if path.startswith("/products/"):
            code = urllib.parse.unquote(path[len("/products/") :])
            if code in PRODUCTS:
                return self.json(200, PRODUCTS[code])
            return self.json(400, {"errors": [{"type": "UnknownIdentifierError"}]})
        if path == "/catalogs/makerCatalog/Online":
            return self.json(200, TREE)
        return self.json(404, {"errors": [{"type": "UnknownResourceError"}]})


@pytest.fixture
def site(monkeypatch, tmp_path):
    fake = FakeSite()
    for name in ("MAKER", "SAP-COMMERCE", "PLAIN"):
        monkeypatch.setenv("PARTCAD_%s_CACHE" % name, str(tmp_path / name.lower()))
    monkeypatch.setattr(pm.Http, "request", lambda http, url, **kwargs: fake.request(http, url, **kwargs))
    return fake


@pytest.fixture
def sap():
    return runpy.run_path(str(SCRIPT), run_name="sap_commerce")


@pytest.fixture
def parameters():
    """The enrich's parameters, with the defaults partcad.yaml declares."""
    import yaml

    config = yaml.safe_load((PACKAGE / "partcad.yaml").read_text(encoding="utf-8"))
    declared = config["repositories"]["sap_commerce"]["parameters"]
    values = {name: d.get("default") for name, d in declared.items()}
    values.update(OCC)
    return values


@pytest.fixture
def index(site, sap, parameters):
    """The site's tree, as 'python3 sap_commerce.py index' builds it, published at its URL."""
    built = sap["Catalogue"]({}, sap["Settings"](parameters)).build_index(log=lambda line: None)
    site.files[INDEX_URL] = json.dumps(built).encode("utf-8")
    site.requested.clear()
    return built


def asker(parameters, country="US", script=SCRIPT):
    def ask(key, subfolder="", **more):
        query = pm.query_of(key)
        query["subfolder"] = subfolder
        request = {
            "key": "%s/%s" % (subfolder, key) if subfolder else key,
            "query": query,
            "parameters": dict(parameters, **more),
            "userInfo": {"country": country},
            "api": "get",
        }
        return runpy.run_path(str(script), init_globals={"request": request}, run_name="get")["output"]["result"]

    return ask


@pytest.fixture
def ask(index, parameters):
    return asker(parameters)


ANGLES = "brackets-plates/angle-brackets"


# --- the declaration ------------------------------------------------------------------


def test_every_parameter_is_declared_and_described(sap):
    import yaml

    config = yaml.safe_load((PACKAGE / "partcad.yaml").read_text(encoding="utf-8"))
    # The plugin, with no site, and nothing of any site's.
    assert list(config["repositories"]) == ["sap_commerce"]
    assert list(config["dependencies"]) == ["pub"]
    declared = config["repositories"]["sap_commerce"]["parameters"]
    assert set(declared) == set(sap["PARAMETERS"]) | {"formats", "source"}
    for name, text in sap["PARAMETERS"].items():
        assert declared[name]["desc"] == text, name
    assert set(OCC) <= set(declared)


def test_the_package_keeps_no_catalogue():
    assert not (PACKAGE / "catalogs").exists()


def test_the_plugin_as_declared_serves_no_site(site):
    ask = asker({})
    meta = ask("meta")
    assert meta["objectKinds"] == [] and "'api', 'modelSearch'" in meta["desc"]
    assert ask("deps") == [] and ask("objects/part") == {} and ask("search/part?q=BRK") == {}
    assert ask("objects/part/BRK100") is None
    assert "enriched" in pm.refusal()["message"]
    assert site.requested == []


@pytest.mark.parametrize(
    "wrong, said",
    [
        ({"api": "http://example.com/occ/v2/x"}, "'api' is https://"),
        ({"modelCode": "no group"}, "its group 'code', or its first"),
        ({"modelCode": "(unclosed"}, "not a regular expression"),
        ({"modelFormats": "dwg:DWG"}, "not a format PartCAD reads"),
        ({"modelFilter": "dimension"}, "'name:value' pairs"),
        ({"modelScale": "stl:inch"}, "not a number"),
        ({"modelQuery": "format:json"}, "asks the model search for {query}"),
        ({"modelSyntax": "graphql"}, "'occ' or 'plain'"),
        ({"catalog": "only"}, "'<catalog>/<version>'"),
        ({"name": "Not A Name"}, "letters, digits and dashes"),
        ({"index": "../elsewhere.json"}, "a file in this package or an https URL"),
    ],
)
def test_a_parameter_that_cannot_be_what_it_says(index, parameters, wrong, said):
    assert asker(dict(parameters, **wrong))("objects/part/BRK100") is None
    assert said in pm.refusal()["message"]


# --- whom it is for -------------------------------------------------------------------------


@pytest.mark.parametrize("country", ["DE", "GB", ""])
def test_anybody_outside_its_countries_is_served_nothing_and_told_why(index, parameters, site, country):
    ask = asker(parameters, country=country)
    meta = ask("meta")
    assert meta["objectKinds"] == [] and "Maker's catalogue is for users in CA, US" in meta["desc"]
    assert ("'%s'" % country if country else "set 'country'") in meta["desc"]
    assert ask("deps") == [] and ask("objects/part/BRK100") is None
    assert site.requested == []


def test_a_catalogue_for_everybody(index, parameters):
    assert asker(dict(parameters, countries=""), country="JP")("deps") == ["brackets-plates", "other"]


# --- building the tree --------------------------------------------------------------------


def test_the_tree_holds_the_categories_that_have_parts(index):
    packages = index["packages"]
    assert packages[""]["children"] == ["brackets-plates", "other"]
    assert packages["brackets-plates"]["children"] == ["angle-brackets", "holdowns", "plates"]
    assert "brackets-plates/nothing-here" not in packages and "fasteners" not in packages


def test_each_product_is_in_the_one_category_the_site_files_it_under(index):
    where = {code: path for path, entry in index["packages"].items() for code in entry["parts"]}
    assert where == {
        "BRK100": ANGLES,
        "BRK200": ANGLES,
        # Found by the product search: the product named so...
        "P2.5A": "brackets-plates/plates",
        # ...and the product whose name begins the code - HD, not HDE.
        "HD2-S1.5": "brackets-plates/holdowns",
        "HD4-S1.5": "brackets-plates/holdowns",
        # Filed under a category the tree does not have, or under none.
        "PIN12-B50": "other",
        "ODD9": "other",
    }
    assert sorted(where) == sorted(index["parts"])
    assert index["parts"]["BRK100"]["files"] == ["BRK100.step", "BRK100.stl"]
    assert index["parts"]["BRK100"]["title"] == "BRK Angle Bracket, 100 mm"
    assert index["products"]["BRK_Bracket"]["url"] == "/anglebrackets_brackets/brk_bracket/p/brk"


# --- what PartCAD is answered ----------------------------------------------------------------


def test_meta_and_deps(ask):
    meta = ask("meta")
    assert meta["searchScope"] == "tree" and meta["suppliers"] == {"//pub/svc/commerce/store:store": {}}
    assert "Categories: brackets-plates, other." in meta["desc"]
    assert ask("meta", ANGLES)["url"] == "https://www.example.com/anglebrackets_brackets/category"
    assert ask("deps", "brackets-plates") == ["angle-brackets", "holdowns", "plates"]
    assert ask("deps", "brackets-plates/none") is None


def test_a_category_lists_its_parts_and_asks_the_site_nothing(ask, site):
    parts = ask("objects/part", ANGLES)
    assert list(parts) == ["BRK100", "BRK200"]
    brk = parts["BRK100"]
    assert brk["type"] == "step" and brk["vendor"] == "maker" and brk["sku"] == "BRK100"
    assert brk["desc"] == "Maker BRK100 - BRK Angle Bracket, 100 mm: its 3D model, BRK100.step."
    assert brk["url"] == "https://www.example.com/anglebrackets_brackets/brk_bracket/p/brk"
    other = ask("objects/part", "other")
    assert other["PIN12-B50"]["count_per_sku"] == 50
    assert other["ODD9"]["type"] == "stl" and other["ODD9"]["scale"] == 25.4
    assert ask("objects/part") == {}
    # The tree, once, and nothing else.
    assert site.requested == [INDEX_URL]


def test_listing_in_the_formats_the_user_prefers(ask):
    assert list(ask("objects/part", ANGLES, formats="stl")) == ["BRK100"]


def test_search_is_answered_from_the_tree(ask, site):
    assert list(ask("search/part?q=brk1")) == ["BRK100"]
    assert list(ask("search/part?q=HD")) == ["HD2-S1.5", "HD4-S1.5"]
    assert list(ask("search/part?q=angle bracket 200")) == ["BRK200"]
    assert list(ask("search/part?q=P", "brackets-plates/plates")) == ["P2.5A"]
    assert site.requested == [INDEX_URL]


def test_naming_a_product_asks_the_site_for_its_files(ask, site):
    brk = ask("objects/part/BRK100")
    assert brk["type"] == "step" and brk["desc"].startswith("Maker BRK100 - BRK Angle Bracket, 100 mm:")
    assert [urllib.parse.urlsplit(u).path for u in site.requested if u != INDEX_URL] == ["/occ/v2/shop/cadSearch"]
    assert ask("objects/part/BRK100;format=stl")["scale"] == 25.4
    assert ask("objects/part/brk100")["sku"] == "BRK100"
    assert ask("objects/part/NOSUCH") is None
    assert "Maker has no 3D model of 'NOSUCH'" in pm.refusal()["message"]


def test_a_part_s_file(ask):
    brk = ask("objects/part/BRK100")
    content = base64.b64decode(ask("files/" + brk["path"]))
    assert content.startswith(b"ISO-10303-21;") and content.endswith(b"/BRK100.step")


def test_the_plugin_says_who_it_is(ask, site, sap):
    ask("objects/part/BRK100")
    assert site.user_agents == {
        "Mozilla/5.0 (compatible; PartCAD-maker/%d; +https://github.com/partcad/svc-commerce-sap)"
        % sap["CACHE_VERSION"]
    }


# --- what PartCAD would not take as a part ---------------------------------------------

REFUSED = {
    "BRK200": {"reason": "its model is 2 solids, and a part is one", "checked": "2026-12-16"},
    "ODD9": "it has faces that belong to no solid",
}


@pytest.fixture
def refusing(index, site, parameters):
    site.files[INDEX_URL] = json.dumps(dict(index, refused=REFUSED)).encode("utf-8")
    return asker(parameters)


def test_a_product_whose_model_is_no_part_is_left_out_and_said_why(refusing, site):
    ask = refusing
    assert list(ask("objects/part", ANGLES)) == ["BRK100"]
    assert "ODD9" not in ask("objects/part", "other") and "PIN12-B50" in ask("objects/part", "other")
    assert ask("meta", ANGLES)["desc"].startswith("Maker's 'Angle Brackets': 1 products with 3D models")
    assert list(ask("search/part?q=brk")) == ["BRK100"]
    assert ask("objects/part/BRK200") is None
    assert pm.refusal()["message"].endswith(
        "Maker BRK200 is left out of the catalogue: its model is 2 solids, and a part is one"
    )
    assert ask("objects/part/odd9") is None
    assert "left out of the catalogue: it has faces that belong to no solid" in pm.refusal()["message"]
    # Refused from the index alone: the site is not asked.
    assert site.requested == [INDEX_URL]


ASSEMBLIES = {
    "BRK200": {"checked": "2026-12-16", "part": "//pub/svc/commerce/maker/angles:BRK200", "components": 3},
    # Its file is a mesh drawn at 25.4 times its numbers, which no assembly reads.
    "ODD9": {"checked": "2026-12-16", "part": "//pub/svc/commerce/maker/other:ODD9", "components": 2},
}


@pytest.fixture
def assembling(index, site, parameters):
    site.files[INDEX_URL] = json.dumps(dict(index, assemblies=ASSEMBLIES)).encode("utf-8")
    return asker(parameters)


def test_a_catalogue_with_no_assemblies_says_it_holds_parts(ask):
    assert ask("meta")["objectKinds"] == ["part"] and ask("objects/assembly", ANGLES) == {}


def test_a_product_whose_model_is_several_bodies_is_an_assembly(assembling, site):
    ask = assembling
    assert ask("meta")["objectKinds"] == ["part", "assembly"] == ask("meta")["searchKinds"]
    assert list(ask("objects/part", ANGLES)) == ["BRK100"]
    (brk,) = ask("objects/assembly", ANGLES).values()
    assert list(ask("objects/assembly", ANGLES)) == ["BRK200"]
    # A 'step' assembly makes a part per body of itself; 'bodies' is an 'ifc' assembly's to say.
    assert brk["type"] == "step" and "bodies" not in brk
    assert brk["vendor"] == "maker" and brk["sku"] == "BRK200" and brk["path"].startswith("BRK200/")
    assert "parameters" not in brk
    assert (
        brk["desc"] == "Maker BRK200 - BRK Angle Bracket, 200 mm: its 3D model, BRK200.step, as an assembly of 3 parts."
    )
    assert ask("meta", ANGLES)["desc"].startswith("Maker's 'Angle Brackets': 2 products with 3D models")
    # A mesh drawn at another scale is read by no assembly: neither part nor assembly.
    assert "ODD9" not in ask("objects/assembly", "other") and "ODD9" not in ask("objects/part", "other")
    assert list(ask("search/assembly?q=brk")) == ["BRK200"]
    assert list(ask("search/part?q=brk")) == ["BRK100"]


def test_an_assembly_is_named_as_one(assembling, site):
    ask = assembling
    named = ask("objects/assembly/BRK200")
    assert named["type"] == "step" and "bodies" not in named and named["sku"] == "BRK200"
    # Its file is served as a part's is.
    assert base64.b64decode(ask("files/" + named["path"])).startswith(b"ISO-10303-21;")
    assert ask("objects/part/BRK200") is None
    assert "Maker BRK200 is an assembly - its model is several bodies" in pm.refusal()["message"]
    assert ask("objects/assembly/BRK100") is None
    assert "Maker BRK100 is no assembly" in pm.refusal()["message"]
    assert ask("objects/assembly/BRK200;format=stl") is None
    assert "takes no parameters" in pm.refusal()["message"]


def test_what_is_refused_is_no_assembly_either(index, site, parameters):
    site.files[INDEX_URL] = json.dumps(dict(index, assemblies=ASSEMBLIES, refused=REFUSED)).encode("utf-8")
    ask = asker(parameters)
    assert ask("objects/assembly", ANGLES) == {} and list(ask("objects/part", ANGLES)) == ["BRK100"]


def test_rebuilding_the_index_keeps_what_was_refused(site, sap, tmp_path, capsys):
    import yaml

    config = tmp_path / "partcad.yaml"
    enrich = {"type": "enrich", "source": "//pub/svc/commerce/sap:sap_commerce", "with": OCC}
    config.write_text(yaml.safe_dump({"repositories": {"maker": enrich}}), encoding="utf-8")
    out = tmp_path / "maker.json"
    previous = {"format": 1, "packages": {}, "parts": {}, "refused": REFUSED, "assemblies": ASSEMBLIES}
    out.write_text(json.dumps(previous), encoding="utf-8")
    assert sap["main"](["sap_commerce.py", "index", str(config), "maker", str(out)]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["refused"] == REFUSED and written["assemblies"] == ASSEMBLIES and "BRK200" in written["parts"]
    err = capsys.readouterr().err
    assert "2 refused products kept" in err and "2 products served as assemblies kept" in err


def test_an_index_is_written_a_line_per_entry(index, sap, tmp_path):
    path = tmp_path / "index.json"
    sap["write_index"](dict(index, refused=REFUSED), str(path))
    text = path.read_text(encoding="utf-8")
    assert json.loads(text) == json.loads(json.dumps(dict(index, refused=REFUSED)))
    lines = text.splitlines()
    assert lines[0] == "{" and lines[-1] == "}"
    parts = [line.split('"')[1] for line in lines if line.startswith('  "') and '"files"' in line]
    # Every part on a line of its own, in the order product codes sort in.
    assert parts == sorted(index["parts"], key=sap["natural"])
    assert '  "BRK200": {"checked": "2026-12-16", "reason": "its model is 2 solids, and a part is one"},' in lines


# --- where the tree is ------------------------------------------------------------------


def test_without_a_tree_the_catalogue_is_flat(index, parameters, site, capsys):
    del site.files[INDEX_URL]
    ask = asker(parameters)
    assert ask("deps") == [] and ask("objects/part") == {}
    assert "there is no index %s" % INDEX_URL in capsys.readouterr().err
    assert ask("objects/part/BRK100")["sku"] == "BRK100"
    assert list(ask("search/part?q=BRK")) == ["BRK100;file=BRK100.step", "BRK200;file=BRK200.step"]


def test_a_tree_of_another_format(index, parameters, site):
    site.files[INDEX_URL] = json.dumps({"format": 99}).encode("utf-8")
    assert asker(parameters)("deps") is None
    assert "not an index of format 1" in pm.refusal()["message"]


def test_a_tree_kept_beside_the_plugin(index, parameters, site, tmp_path):
    folder = tmp_path / "package"
    (folder / "catalogs").mkdir(parents=True)
    (folder / "sap_commerce.py").write_bytes(SCRIPT.read_bytes())
    (folder / "catalogs" / "maker.json").write_text(json.dumps(index), encoding="utf-8")
    del site.files[INDEX_URL]
    ask = asker(dict(parameters, index="catalogs/maker.json"), script=folder / "sap_commerce.py")
    assert ask("deps") == ["brackets-plates", "other"]
    assert site.requested == []


# --- a site whose search answers products, each listing its files -----------------------------

PLAIN = {
    "api": "https://www.example.org/occ/v2/global",
    "name": "plain",
    "title": "Plainco",
    "storefront": "https://www.example.org/en",
    "vendor": "plainco",
    "index": "https://raw.githubusercontent.com/example/plainco/main/catalogs/index.json",
    "modelSearch": "https://www.example.org/api/search",
    "modelSyntax": "plain",
    "modelFirstPage": 1,
    "modelQuery": "query:{query} page:{page} filter:Type:Download",
    "modelPageSize": 24,
    "modelResults": "hits",
    "modelPages": "paging.pageCount",
    "modelName": "values.Name",
    "modelCode": "^(?P<code>[^ |]+) [|] (?P<sku>[0-9]+)$",
    "modelFiles": "values.Files",
    "modelUrl": "Url",
    "modelFormat": "Format",
    "modelFormats": "step:STEP iges:IGS",
}
PLAIN_INDEX = {
    "format": 1,
    "api": PLAIN["api"],
    "built": "2026-12-16",
    "packages": {
        "": {"children": ["sensors"], "parts": []},
        "sensors": {"name": "Sensors", "id": "g1", "url": "/catalog/sensors/c/g1", "children": [], "parts": ["S-100"]},
    },
    "parts": {"S-100": {"sku": "1000100", "page": "/p/p100"}},
    "products": {},
}


@pytest.fixture
def plain(site, monkeypatch):
    site.files[PLAIN["index"]] = json.dumps(PLAIN_INDEX).encode("utf-8")
    record = {
        "values": {
            "Name": "S-100 | 1000100",
            "Files": json.dumps(
                [
                    {"Url": "/media/cad/S%23100/S%23100.STEP", "Format": "STEP"},
                    {"Url": "/media/cad/S%23100/S%23100.IGS", "Format": "IGS"},
                    {"Url": "/media/cad/S%23100/S%23100.PDF", "Format": "PDF"},
                ]
            ),
        }
    }
    real = site.request

    def request(http, url, **kwargs):
        if url.startswith(PLAIN["modelSearch"]):
            site.requested.append(url)
            params = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            assert params["page"] == ["1"] and params["filter"] == ["Type:Download"]
            hits = [record] if params["query"][0] in record["values"]["Name"] else []
            return FakeSite.json(200, {"hits": hits, "paging": {"pageCount": 1}})
        if url.startswith("https://www.example.org/media/"):
            site.requested.append(url)
            return pm.Response(200, {}, b"ISO-10303-21; " + urllib.parse.urlsplit(url).path.encode(), url)
        return real(http, url, **kwargs)

    monkeypatch.setattr(pm.Http, "request", lambda http, url, **kwargs: request(http, url, **kwargs))
    return asker(PLAIN, country="JP")


def test_a_product_per_result_listing_its_files(plain, site):
    sensor = plain("objects/part", "sensors")["S-100"]
    # Ordered by what the result's name says, at the page the tree says.
    assert sensor["type"] == "step" and sensor["sku"] == "1000100"
    assert sensor["url"] == "https://www.example.org/en/p/p100"
    # The tree names no files: the best of the format, which naming it finds.
    content = base64.b64decode(plain("files/" + sensor["path"]))
    assert content.endswith(b"/media/cad/S%23100/S%23100.STEP")
    named = plain("objects/part/S-100;format=iges")
    assert named["type"] == "iges" and named["path"].endswith("/S_100.IGS")


def test_caps_and_the_command_line(sap, capsys):
    request = {"api": "caps"}
    assert runpy.run_path(str(SCRIPT), init_globals={"request": request}, run_name="caps")["output"] == {}
    assert sap["main"](["sap_commerce.py"]) == 2
    assert "index <partcad.yaml> <repository> [<file>]" in capsys.readouterr().err


def test_an_ifc_model_of_several_bodies_is_an_ifc_assembly_that_says_so(site, sap, parameters):
    """An 'ifc' assembly makes a part per element unless it says 'bodies: parts'; a 'step' one needs no saying."""
    params = dict(parameters, modelFormats="ifc:IFC " + parameters["modelFormats"])
    site.results = [result("BRK200", "IFC") if each == result("BRK200", "STEP") else each for each in site.results]
    built = sap["Catalogue"]({}, sap["Settings"](params)).build_index(log=lambda line: None)
    site.files[INDEX_URL] = json.dumps(dict(built, assemblies=ASSEMBLIES)).encode("utf-8")
    named = asker(params)("objects/assembly/BRK200")
    assert named["type"] == "ifc" and named["bodies"] == "parts" and named["path"].endswith(".ifc")
