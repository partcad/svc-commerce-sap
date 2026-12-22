#!/usr/bin/env python3
#
# svc-commerce-sap, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which parts of a catalogue PartCAD would not take as a part, and why - and which are assemblies.

    python3 tools/check_parts.py --root <dir> --into <file.json> <part>...
    python3 tools/check_parts.py --root <dir> --into <index.json> --index <index.json> \\
        --package <package> [--codes <code>... | --sample <n>]

Builds each part with PartCAD - the 'partcad' this runs with, in its sandboxes,
as 'pc' would - from a context opened at '--root': a package the parts can be
named from, such as a checkout of partcad-index whose svc/commerce/partcad.yaml
points the catalogue's package at a checkout of it (``type: local``). Each part
is judged as PartCAD judges every part it builds ('wrapper_common.solid_problems',
asked through 'Shape.get_solidity_async'), and by one rule more: a part is one
solid. A part that fails is added to the ``refused`` object of the JSON file
'--into' names - this plugin's index, or the list a plugin of another kind reads
- as ``"<code>": {"reason": ..., "checked": <date>, "part": <name checked>}``, and
the catalogue leaves it out from then on. A part that could not be built for any
other reason - a download that failed, a site that did not answer - is said, and
not refused: that is no fact about the model.

A part refused for being several solids is read again as an assembly: its model,
a STEP or an IFC file, declared as a 'step' assembly, or an 'ifc' one with
``bodies: parts``, in a package of its own, a part per component and per body. Where every
part of that is one solid, the product is an assembly rather than refused, and
goes into the ``assemblies`` object instead, as ``"<code>": {"checked": ...,
"part": ..., "components": <how many parts>}`` - which the catalogue serves as
an assembly. Where one is not, the product is refused, and the reason says
which part and why. That needs a PartCAD that makes a STEP product of several
solids a part per solid, and reads an IFC assembly's ``bodies``.

With '--index', the parts are named from the index: every product of it, those
'--codes' names, or '--sample' of them at random ('--seed'), each in the
category the index files it under in '--package', the catalogue's package.
Products the index refuses, or serves as assemblies, already are not checked
again: the catalogue no longer serves them as parts. To check one again, take it
out of its list first.

'--country' is the country PartCAD tells the plugins ($PC_COUNTRY), for a
catalogue that serves some countries only. '@<file>' reads arguments from a
file, one per line: a long list of parts.
"""

import argparse
import asyncio
import json
import logging
import os
import random
import sys
from datetime import datetime, timezone

TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


def code_of(name):
    """The product code a part's name is: what follows the package, without parameters."""
    return name.rpartition(":")[2].split(";", 1)[0]


def names_from_index(index, package, codes=None, sample=None, seed=0):
    """The full names of an index's products, in the categories it files them under."""
    where = {}
    for path, entry in (index.get("packages") or {}).items():
        for code in entry.get("parts") or []:
            where.setdefault(code, path)
    judged = set(index.get("refused") or {}) | set(index.get("assemblies") or {})
    wanted = [c for c in (codes or sorted(where)) if c not in judged]
    missing = [c for c in wanted if c not in where]
    if missing:
        raise SystemExit("the index has no product %s" % ", ".join(missing))
    if sample is not None:
        wanted = random.Random(seed).sample(wanted, min(sample, len(wanted)))
    return ["%s%s:%s" % (package, "/" + where[c] if where[c] else "", c) for c in wanted]


class Errors(logging.Handler):
    """The errors PartCAD logs while a part is built: why a part whose type builds solids came back as nothing."""

    def __init__(self):
        super().__init__(logging.ERROR)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def verdict(solidity, name, errors):
    """(why the part is refused, or None; why it could not be judged, or None)."""
    if solidity is None:
        said = [m for m in errors if "%s is not a solid" % name in m]
        if said:
            return said[-1].split(" is not a solid: ", 1)[-1].split(" (its type builds solids", 1)[0], None
        return None, "it could not be built%s" % (": " + errors[-1] if errors else "")
    reasons = list(solidity.get("problems") or [])
    solids = solidity.get("solids") or 0
    if solids > 1:
        reasons.insert(0, "its model is %d solids, and a part is one" % solids)
    return ("; ".join(reasons) or None), None


# The assembly types that read a part type's file as an assembly, by the file's extension.
ASSEMBLY_TYPES = {".step": "step", ".stp": "step", ".ifc": "ifc"}
SEVERAL_SOLIDS = "solids, and a part is one"


def leaves(assembly):
    """The parts an assembly is made of, at any depth, each once."""
    found = {}
    for child in assembly.children:
        item = child.item
        if hasattr(item, "children"):
            found.update({part.name: part for part in leaves(item)})
        else:
            found.setdefault(item.name, item)
    return list(found.values())


async def as_assembly(part, errors):
    """(how many parts the model of 'part' is read as an assembly, or None; why it is no assembly, or None)."""
    import shutil
    import tempfile

    source = getattr(part, "path", None) or (getattr(part, "config", None) or {}).get("path")
    extension = os.path.splitext(source or "")[1].lower()
    kind = ASSEMBLY_TYPES.get(extension)
    if not source or not os.path.isfile(source):
        return None, "no file of its model is there to read as an assembly"
    if kind is None:
        return None, "its model is %s, which no assembly reads" % (extension.lstrip(".").upper() or "a file")

    import partcad

    folder = tempfile.mkdtemp(prefix="check-assembly-")
    try:
        shutil.copy(source, os.path.join(folder, "product" + extension))
        with open(os.path.join(folder, "partcad.yaml"), "w", encoding="utf-8") as f:
            f.write(
                "name: //check\nassemblies:\n  product:\n    type: %s\n    path: product%s\n%s"
                % (kind, extension, "    bodies: parts\n" if kind == "ifc" else "")
            )
        ctx = partcad.init(folder)
        assembly = ctx.get_assembly("//check:product")
        if assembly is None:
            return None, "read as an assembly, it could not be built"
        try:
            # Instantiated, not only built: what is built may come from the
            # cache, which keeps the shape and not the parts it is made of.
            await assembly.do_instantiate()
        except Exception as e:  # pylint: disable=broad-except
            return None, "read as an assembly, it could not be built: %s" % e
        parts = leaves(assembly)
        if not parts:
            return None, "read as an assembly, it holds no part"
        for each in parts:
            del errors[:]
            solidity = await each.get_solidity_async(ctx)
            why, failed = verdict(solidity, each.name, errors)
            if why or failed:
                return None, "read as an assembly, its part %s: %s" % (each.name.partition("/")[2], why or failed)
        return len(parts), None
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def check(ctx, name, errors):
    part = ctx.get_part(name)
    if part is None:
        return None, "PartCAD finds no such part"
    try:
        solidity = await part.get_solidity_async(ctx)
    except Exception as e:  # pylint: disable=broad-except
        return None, "it could not be built: %s" % e
    return verdict(solidity, name, errors)


async def check_all(ctx, names, errors, into):
    """Check every part, one at a time - a site is asked for one model at a time - and keep the lists as they grow."""
    refused, assemblies, unjudged = {}, {}, 0
    for number, name in enumerate(names, 1):
        errors.messages = []
        why, failed = await check(ctx, name, errors.messages)
        if why and SEVERAL_SOLIDS in why:
            components, not_one = await as_assembly(ctx.get_part(name), errors.messages)
            if components:
                assemblies[code_of(name)] = {"checked": TODAY, "part": name, "components": components}
                update(into, refused, assemblies)
                print("[%d/%d] %s: an assembly of %d parts" % (number, len(names), name, components), flush=True)
                continue
            why = "%s; %s" % (why, not_one)
        if why:
            refused[code_of(name)] = {"reason": why, "checked": TODAY, "part": name}
            update(into, refused, assemblies)
            print("[%d/%d] %s: refused: %s" % (number, len(names), name, why), flush=True)
        elif failed:
            unjudged += 1
            print("[%d/%d] %s: not judged: %s" % (number, len(names), name, failed), flush=True)
        else:
            print("[%d/%d] %s: a part" % (number, len(names), name), flush=True)
    return refused, assemblies, unjudged


def update(path, refused, assemblies=None):
    """Add to the 'refused' and 'assemblies' objects of the JSON file at 'path', keeping the rest of it.

    A product is in one of the two: one found to be an assembly leaves the
    refused, and the other way round. Written as every index is
    ('sap_commerce.write_index'): a line per entry.
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("refused", {}).update(refused)
    for code in refused:
        (data.get("assemblies") or {}).pop(code, None)
    if assemblies:
        data.setdefault("assemblies", {}).update(assemblies)
        for code in assemblies:
            data["refused"].pop(code, None)
    writer()(data, path)


def writer():
    """'sap_commerce.write_index', from the plugin beside this script, which runs with PartCAD's toolkit on its path."""
    import runpy

    wrappers = os.environ.get("PARTCAD_WRAPPERS")
    if not wrappers:
        import partcad

        wrappers = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
    if wrappers not in sys.path:
        sys.path.insert(0, wrappers)
    plugin = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "sap_commerce.py")
    return runpy.run_path(plugin, run_name="sap_commerce")["write_index"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0], fromfile_prefix_chars="@")
    parser.add_argument("--root", required=True, help="the package to open PartCAD's context at")
    parser.add_argument("--into", required=True, help="the JSON file whose 'refused' object is added to")
    parser.add_argument("--index", help="name the parts from this index of the plugin")
    parser.add_argument("--package", help="with --index: the catalogue package, e.g. //pub/svc/commerce/sick/products")
    parser.add_argument("--codes", nargs="*", help="with --index: these products only")
    parser.add_argument("--sample", type=int, help="with --index: this many products, at random")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--country", help="the country PartCAD tells the plugins")
    parser.add_argument("parts", nargs="*", help="the parts to check, by full name")
    args = parser.parse_args(argv)

    names = list(args.parts)
    if args.index:
        if not args.package:
            parser.error("--index needs --package")
        with open(args.index, "r", encoding="utf-8") as f:
            names += names_from_index(json.load(f), args.package.rstrip("/"), args.codes, args.sample, args.seed)
    if not names:
        parser.error("name the parts to check, or --index")
    if args.country:
        os.environ["PC_COUNTRY"] = args.country

    import partcad

    errors = Errors()
    logging.getLogger().addHandler(errors)
    ctx = partcad.init(os.path.abspath(args.root))
    refused, assemblies, unjudged = asyncio.run(check_all(ctx, names, errors, args.into))
    print(
        "%d checked: %d refused, %d assemblies, %d not judged, %d parts"
        % (len(names), len(refused), len(assemblies), unjudged, len(names) - len(refused) - len(assemblies) - unjudged),
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
