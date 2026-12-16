#!/usr/bin/env python3
#
# svc-commerce-sap, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Write catalogs/sick.json: SICK's products with 3D models, by the category SICK files each one under.

    python3 tools/sick_index.py [--work <directory>]

sick.com is built on SAP Commerce, but its OCC API answers a product by its
code and nothing else: its catalogue, its search and its downloads are a
FactFinder search (www.sick.com/api/fact-finder), which its pages ask in the
visitor's browser. So the category tree and the products in it are read from
that search once, here, and kept in the package:

- every current product variant (``DefType: ProductVariant`` under
  ``Products``): its type code (``DefName``, WL12-3P2431), what it is ordered
  by (``PartNumber``, 1041436), its page (``DefArticleNo``, p241310), and the
  category it is filed under (``PrimaryCategoryPath``, with its codes in
  ``CategoryCode`` and its slugs in ``DefUrl``) - each variant in that one
  category only;
- which of them have a CAD download (``Support/Downloads/CAD``, whose record
  for a product is ``cad<page>``): a variant without one is left out.

A page of the search is a thousand records, and sick.com is asked a page every
four seconds, as its robots.txt asks; what each page held is kept in the work
directory, so a run that stops starts again where it stopped. It is a few
gigabytes over the wire - the search answers each record whole - and some ten
minutes.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "catalogs", "sick.json")
SEARCH = "https://www.sick.com/api/fact-finder/search/enUS-sick"
USER_AGENT = "Mozilla/5.0 (compatible; PartCAD-sick; +https://github.com/partcad/svc-commerce-sap)"
PAGE = 1000
DELAY = 4
INDEX_FORMAT = 1


def fetch(params, work, name):
    """The search's answer to 'params', reduced by 'reduce' and kept in 'work' as 'name'."""
    path = os.path.join(work, name)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    url = SEARCH + "?" + urllib.parse.urlencode(params, doseq=True)
    for attempt in range(4):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(request, timeout=300) as answer:
                body = json.loads(answer.read().decode("utf-8"))
            break
        except Exception as e:  # a reset, a timeout: wait, and ask again
            print("%s: %s" % (name, e), file=sys.stderr)
            time.sleep(DELAY * (attempt + 2))
    else:
        raise SystemExit("sick.com did not answer %s" % url)
    time.sleep(DELAY)
    kept = {"pages": (body.get("paging") or {}).get("pageCount"), "hits": [h for h in body.get("hits") or []]}
    if name.startswith("variants"):
        kept["hits"] = [variant(h.get("masterValues") or {}) for h in kept["hits"]]
    else:
        kept["hits"] = [h.get("id") for h in kept["hits"]]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(kept, f)
    return kept


def variant(values):
    """What is kept of a variant's record."""
    path = values.get("PrimaryCategoryPath") or values.get("DefCategoryPath") or []
    if path and isinstance(path[0], list):
        path = path[0]
    return {
        "code": values.get("DefName"),
        "sku": values.get("PartNumber"),
        "page": values.get("DefArticleNo"),
        "path": path,
        "codes": values.get("CategoryCode") or [],
        "url": values.get("DefUrl"),
        "family": values.get("ProductFamilyName"),
    }


def all_pages(params, work, prefix):
    first = fetch(dict(params, page=1), work, "%s-1.json" % prefix)
    hits = list(first["hits"])
    pages = int(first.get("pages") or 1)
    for number in range(2, pages + 1):
        hits.extend(fetch(dict(params, page=number), work, "%s-%d.json" % (prefix, number))["hits"])
        print("%s: page %d of %d" % (prefix, number, pages), file=sys.stderr)
    return hits


def slugs_of(url, depth):
    """The category slugs of a product's page: /catalog/products/<slug>/.../<variant>/p/<page>."""
    parts = [p for p in urllib.parse.urlsplit(url or "").path.split("/") if p]
    if "products" in parts:
        parts = parts[parts.index("products") + 1 :]
    if "p" in parts:
        parts = parts[: parts.index("p")]
    return parts[:depth]


def slug_of(name):
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "category"


def natural(code):
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", code)]


def build(variants, with_cad):
    packages = {"": {"children": [], "parts": []}}
    parts, left = {}, 0
    for v in variants:
        code, sku, page = v.get("code"), str(v.get("sku") or ""), v.get("page")
        path = list(v.get("path") or [])
        if path and path[0] == "Products":
            path, codes = path[1:], list(v.get("codes") or [])[1:]
        else:
            left += 1
            continue
        if not code or not page or page not in with_cad or not path:
            left += 1
            continue
        if any(c in code for c in ":;,=#%*?[]") or code in parts:
            left += 1
            continue
        slugs = slugs_of(v.get("url"), len(path))
        if len(slugs) != len(path):
            slugs = [slug_of(name) for name in path]
        here = ""
        for depth, (name, slug) in enumerate(zip(path, slugs)):
            where = slug if not here else here + "/" + slug
            if where not in packages:
                packages[where] = {"name": name, "children": [], "parts": []}
                if depth < len(codes):
                    packages[where]["id"] = codes[depth]
                    packages[where]["url"] = "/catalog/%s/c/%s" % (where, codes[depth])
                packages[here]["children"].append(slug)
            here = where
        packages[here]["parts"].append(code)
        parts[code] = {"sku": sku, "page": "/p/%s" % page} if sku and sku != code else {"page": "/p/%s" % page}
    for entry in packages.values():
        entry["children"].sort()
        entry["parts"].sort(key=natural)
    print("%d parts in %d categories; %d variants left out" % (len(parts), len(packages) - 1, left), file=sys.stderr)
    return {
        "format": INDEX_FORMAT,
        "api": "https://www.sick.com/occ/v2/us",
        "built": date.today().isoformat(),
        "packages": packages,
        "parts": parts,
        "products": {},
    }


def write(index, path):
    """One line per package and per part, so that a rebuilt index is a diff to read."""
    with open(path, "w", encoding="utf-8") as f:
        f.write("{\n")
        for key in ("format", "api", "built"):
            f.write(" %s: %s,\n" % (json.dumps(key), json.dumps(index[key])))
        for key in ("packages", "parts"):
            f.write(" %s: {\n" % json.dumps(key))
            items = sorted(index[key].items(), key=lambda item: item[0] if key == "packages" else natural(item[0]))
            for n, (name, value) in enumerate(items):
                comma = "," if n < len(items) - 1 else ""
                f.write(
                    "  %s: %s%s\n" % (json.dumps(name), json.dumps(value, sort_keys=True, ensure_ascii=False), comma)
                )
            f.write(" },\n")
        f.write(' "products": {}\n}\n')


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--work", default=os.path.join(HERE, "..", ".sick-index"))
    args = parser.parse_args(argv[1:])
    os.makedirs(args.work, exist_ok=True)
    cad = all_pages(
        {"query": "*", "hitsPerPage": PAGE, "filter": ["DefType:Download", "DefCategoryPath:Support/Downloads/CAD"]},
        args.work,
        "cad",
    )
    with_cad = {i[3:] for i in cad if isinstance(i, str) and i.startswith("cad")}
    print("%d products have a CAD download" % len(with_cad), file=sys.stderr)
    variants = all_pages(
        {"query": "*", "hitsPerPage": PAGE, "filter": ["DefType:ProductVariant", "DefCategoryPath:Products"]},
        args.work,
        "variants",
    )
    write(build(variants, with_cad), os.path.abspath(OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
