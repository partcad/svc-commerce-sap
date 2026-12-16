#
# svc-commerce-sap, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests of 'tools/check_parts.py': which parts it names, how it judges them, and how it keeps the list.

PartCAD itself is not run: a part is whatever answers 'get_solidity_async' the
way PartCAD's 'Shape' does, and a context whatever hands such parts out.
"""

import asyncio
import json
import pathlib
import runpy

import pytest

PACKAGE = pathlib.Path(__file__).resolve().parent.parent
TOOL = PACKAGE / "tools" / "check_parts.py"

INDEX = {
    "format": 1,
    "packages": {
        "": {"children": ["angles"], "parts": ["ROOT1"]},
        "angles": {"children": ["small"], "parts": ["A2", "A10"]},
        "angles/small": {"children": [], "parts": ["S1"]},
    },
    "parts": {"ROOT1": {}, "A2": {}, "A10": {}, "S1": {}},
    "refused": {"S1": {"reason": "it holds no solid", "checked": "2026-12-01", "part": "//pub/m/angles/small:S1"}},
}


@pytest.fixture
def tool():
    return runpy.run_path(str(TOOL), run_name="check_parts")


def test_a_part_s_code_is_its_name_without_its_package_or_parameters(tool):
    assert tool["code_of"]("//pub/svc/commerce/sick/sick/safety:1234567;format=stl") == "1234567"
    assert tool["code_of"]("//pub/m:TTF4.2X35 PH2") == "TTF4.2X35 PH2"


def test_the_parts_of_an_index_are_named_in_the_categories_it_files_them_under(tool):
    names = tool["names_from_index"](INDEX, "//pub/m")
    # Not S1: the catalogue no longer serves what it refuses.
    assert names == ["//pub/m/angles:A10", "//pub/m/angles:A2", "//pub/m:ROOT1"]
    assert tool["names_from_index"](INDEX, "//pub/m", codes=["A2"]) == ["//pub/m/angles:A2"]
    assert len(tool["names_from_index"](INDEX, "//pub/m", sample=2, seed=3)) == 2
    assert tool["names_from_index"](INDEX, "//pub/m", sample=2, seed=3) == tool["names_from_index"](
        INDEX, "//pub/m", sample=2, seed=3
    )
    with pytest.raises(SystemExit, match="the index has no product NOPE"):
        tool["names_from_index"](INDEX, "//pub/m", codes=["NOPE"])


@pytest.mark.parametrize(
    "solidity, errors, said",
    [
        ({"solids": 1, "problems": []}, [], (None, None)),
        ({"solids": 2, "problems": []}, [], ("its model is 2 solids, and a part is one", None)),
        (
            {"solids": 3, "problems": ["OCCT finds it invalid"]},
            [],
            ("its model is 3 solids, and a part is one; OCCT finds it invalid", None),
        ),
        ({"solids": 0, "problems": ["it holds no solid"]}, [], ("it holds no solid", None)),
        (
            {"solids": 1, "problems": ["it has faces that belong to no solid"]},
            [],
            ("it has faces that belong to no solid", None),
        ),
        # A part whose type builds solids is no part at all when it is not
        # one, and PartCAD says why in its log.
        (
            None,
            [
                "//pub/m:X is not a solid: a solid in it is open"
                " (its type builds solids, so this is a part it could not read)"
            ],
            ("a solid in it is open", None),
        ),
        (
            None,
            ["Failed to download https://example.com/x.step"],
            (None, "it could not be built: Failed to download https://example.com/x.step"),
        ),
        (None, [], (None, "it could not be built")),
    ],
)
def test_a_part_is_judged_as_partcad_judges_it_and_as_one_solid(tool, solidity, errors, said):
    assert tool["verdict"](solidity, "//pub/m:X", errors) == said


class Part:
    def __init__(self, solidity):
        self.solidity = solidity

    async def get_solidity_async(self, ctx):
        if isinstance(self.solidity, Exception):
            raise self.solidity
        return self.solidity


class Context:
    def __init__(self, parts):
        self.parts = parts

    def get_part(self, name):
        return self.parts.get(name)


def test_what_is_refused_is_added_to_the_list_and_the_rest_of_the_file_is_kept(tool, tmp_path, capsys):
    path = tmp_path / "index.json"
    path.write_text(json.dumps(INDEX), encoding="utf-8")
    ctx = Context(
        {
            "//pub/m/angles:A2": Part({"solids": 2, "problems": []}),
            "//pub/m/angles:A10": Part({"solids": 1, "problems": []}),
            "//pub/m:ROOT1": Part(RuntimeError("the site did not answer")),
        }
    )
    names = ["//pub/m/angles:A2", "//pub/m/angles:A10", "//pub/m:ROOT1", "//pub/m:GONE"]
    errors = tool["Errors"]()
    refused, assemblies, unjudged = asyncio.run(tool["check_all"](ctx, names, errors, str(path)))
    assert list(refused) == ["A2"] and assemblies == {} and unjudged == 2

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["parts"] == INDEX["parts"] and written["packages"] == INDEX["packages"]
    assert written["refused"]["S1"] == INDEX["refused"]["S1"]
    # Read again as an assembly, which a part with no file cannot be.
    assert written["refused"]["A2"] == {
        "reason": "its model is 2 solids, and a part is one; no file of its model is there to read as an assembly",
        "checked": tool["TODAY"],
        "part": "//pub/m/angles:A2",
    }
    # A line per entry, as every index is written.
    lines = path.read_text(encoding="utf-8").splitlines()
    assert any(line.startswith('  "A2": {"checked": ') for line in lines)

    out = capsys.readouterr().out
    assert "[1/4] //pub/m/angles:A2: refused: its model is 2 solids, and a part is one; no file" in out
    assert "[2/4] //pub/m/angles:A10: a part" in out
    assert "[3/4] //pub/m:ROOT1: not judged: it could not be built: the site did not answer" in out
    assert "[4/4] //pub/m:GONE: not judged: PartCAD finds no such part" in out


def test_the_command_line_wants_parts_to_check(tool, capsys):
    with pytest.raises(SystemExit):
        tool["main"](["--root", ".", "--into", "x.json"])
    assert "name the parts to check, or --index" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        tool["main"](["--root", ".", "--into", "x.json", "--index", "x.json"])
    assert "--index needs --package" in capsys.readouterr().err


def test_a_product_of_several_solids_is_read_again_as_an_assembly(tool, tmp_path, monkeypatch, capsys):
    path = tmp_path / "index.json"
    path.write_text(json.dumps(dict(INDEX, refused={})), encoding="utf-8")
    ctx = Context(
        {
            "//pub/m/angles:A2": Part({"solids": 3, "problems": []}),
            "//pub/m/angles:A10": Part({"solids": 2, "problems": []}),
            "//pub/m:ROOT1": Part({"solids": 0, "problems": ["it holds no solid"]}),
        }
    )
    read = []

    async def as_assembly(part, errors):
        read.append(part)
        if part is ctx.parts["//pub/m/angles:A2"]:
            return 3, None
        return None, "read as an assembly, its part bracket_solid2: it holds no solid"

    monkeypatch.setitem(tool["check_all"].__globals__, "as_assembly", as_assembly)
    names = ["//pub/m/angles:A2", "//pub/m/angles:A10", "//pub/m:ROOT1"]
    refused, assemblies, unjudged = asyncio.run(tool["check_all"](ctx, names, tool["Errors"](), str(path)))
    # Read again only what was refused for being several solids.
    assert read == [ctx.parts["//pub/m/angles:A2"], ctx.parts["//pub/m/angles:A10"]]
    assert assemblies == {"A2": {"checked": tool["TODAY"], "part": "//pub/m/angles:A2", "components": 3}}
    assert refused["A10"]["reason"] == (
        "its model is 2 solids, and a part is one; read as an assembly, its part bracket_solid2: it holds no solid"
    )
    assert refused["ROOT1"]["reason"] == "it holds no solid"
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["assemblies"] == assemblies and set(written["refused"]) == {"A10", "ROOT1"}
    assert "[1/3] //pub/m/angles:A2: an assembly of 3 parts" in capsys.readouterr().out


def test_a_product_is_in_one_list_or_the_other(tool, tmp_path):
    path = tmp_path / "index.json"
    entry = {"checked": "2026-12-16", "part": "//pub/m/angles:A2"}
    path.write_text(json.dumps({"format": 1, "refused": {"A2": dict(entry, reason="2 solids")}}), encoding="utf-8")
    tool["update"](str(path), {}, {"A2": dict(entry, components=2)})
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["refused"] == {} and written["assemblies"]["A2"]["components"] == 2
    tool["update"](str(path), {"A2": dict(entry, reason="it holds no solid")})
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["assemblies"] == {} and written["refused"]["A2"]["reason"] == "it holds no solid"


def test_what_no_assembly_reads_stays_refused(tool, tmp_path):
    mesh = tmp_path / "bracket.stl"
    mesh.write_text("solid bracket\nendsolid bracket\n")

    class Mesh:
        path = str(mesh)
        config = {}

    assert asyncio.run(tool["as_assembly"](Mesh(), [])) == (None, "its model is STL, which no assembly reads")


def test_products_served_as_assemblies_are_not_named_again(tool):
    index = dict(INDEX, assemblies={"A2": {"components": 3}})
    assert tool["names_from_index"](index, "//pub/m") == ["//pub/m/angles:A10", "//pub/m:ROOT1"]
