# SAP Commerce catalogues for PartCAD

`//pub/svc/commerce/sap`: the catalogues of manufacturers whose sites are built
on SAP Commerce, as PartCAD parts - a part per product code, built from the
product's own 3D model, by the manufacturer's own categories, and ordered by
what the manufacturer orders it by.

| Catalogue                                   | Declared in                              | Products with 3D models | Categories |
|---------------------------------------------|------------------------------------------|-------------------------|------------|
| `//pub/svc/commerce/simpson-strong-tie/us`  | [Simpson Strong-Tie's package](https://github.com/partcad/svc-commerce-simpson-strong-tie) (`strongtie_us`) | 3,620 (IFC, STL) | 161 |
| `//pub/svc/commerce/sick/products`          | [SICK's package](https://github.com/partcad/svc-commerce-sick) (`sick`) | 36,649 (STEP, IGES) | 570 |

## Usage

A catalogue is an `enrich` of this package's `sap_commerce`, in the package of
the manufacturer it is of:

```yaml
repositories:
  sick:
    type: enrich
    source: //pub/svc/commerce/sap:sap_commerce
    with:
      api: https://www.sick.com/occ/v2/us
      index: https://raw.githubusercontent.com/partcad/svc-commerce-sick/main/catalogs/sick.json
      modelSearch: https://www.sick.com/api/fact-finder/search/enUS-sick
      ...
dependencies:
  products:
    type: external
    plugin: :sick
```

## One plugin, enriched by each site

SAP Commerce (Hybris) is what many manufacturers' shops and catalogues are
built on, and its storefronts are all built from one REST API, OCC
(`https://<host>/occ/v2/<base site>/...`), which their pages ask in the
visitor's browser: `products/<code>`,
`products/search?query=<text>:relevance:<facet>:<value>`, and
`catalogs/<catalog>/<version>`, the category tree. What OCC has no standard for
is the CAD file of a product, which each site serves from a search of its own -
and some sites keep their catalogue in a search beside OCC, too.

So `sap_commerce.py` takes everything that differs from one site to the next
as a parameter, and is declared here once, as `sap_commerce`, with no site:
each catalogue is an `enrich` of it, in the manufacturer's package. A value
in a `with:` cannot hold `,`, `;` or `=` - they spell a part's parameters in its
name - so a list is separated by blanks and a pair by a colon.

| Parameter | What it is | strongtie.com | sick.com |
|---|---|---|---|
| `api` | the OCC API of the base site | `https://api-ordering.strongtie.com/occ/v2/sstpim` | `https://www.sick.com/occ/v2/us` |
| `name`, `title` | its short name (cache, User-Agent), and whose it is | `strongtie-us`, `Simpson Strong-Tie` | `sick`, `SICK` |
| `storefront` | the site whose pages the products are on | `https://www.strongtie.com` | `https://www.sick.com/us/en` |
| `vendor`, `packPattern` | the vendor a part is ordered from, and how many come in one of a code | `simpson-strong-tie`, `-R(\d+)E?$` | `sick` |
| `countries` | the users' countries it is for; empty for everybody | `US` | |
| `suppliers` | the providers its products are quoted at | Home Depot's and Lowe's | |
| `catalog` | the OCC catalog the tree is read from | `sstb2bProductCatalog/Online` | |
| `index` | the URL the catalogue's package publishes its tree at | `.../svc-commerce-simpson-strong-tie/main/catalogs/us.json` | `.../svc-commerce-sick/main/catalogs/sick.json` |
| `modelSearch`, `modelQuery` | the site's search of its 3D models, and what it is asked (`name:value`, with `{query}` and `{page}`) | `{api}/aggregatedSearch`, `v:{query} format:json page:{page} ...` | `https://www.sick.com/api/fact-finder/search/enUS-sick`, `query:{query} page:{page} filter:DefType:Download ...` |
| `modelSyntax`, `modelFirstPage` | how the search is asked - OCC's `<text>:relevance:<facet>:<value>`, or the text - and its first page's number | `occ`, `0` | `plain`, `1` |
| `modelResults`, `modelPages`, `modelPageSize` | where its answer's results and page count are | `brResults.drawing.searchPageData.results`, ... | `hits`, `paging.pageCount`, `24` |
| `modelName`, `modelCode` | the field naming a result, and how the product code (and what it is ordered by, the group `sku`) is read from it | `drawingName`, `^(.+?) Multi View \(3d\)$` | `masterValues.DefName`, `^(?P<code>[^ \|]+) [\|] (?P<sku>[0-9]+)$` |
| `modelFiles` | where a result's files are, when a result is a product with several | | `masterValues.DownloadJson` |
| `modelUrl`, `modelFormat`, `modelFormats` | a file's URL, its format, and the formats PartCAD reads as the site calls them | `url`, `fileType`, `ifc:IFC stl:STL` | `DefUrl`, `Format`, `step:STEP iges:IGS` |
| `modelFilter` | facets the search is narrowed by (`occ`), and fields every result holds | `drawingDimension:3D` | |
| `modelScale` | what a format's files are scaled by | `stl:25.4` (inches) | |

A part is a product code that has a 3D model: built from it, ordered by the
site's own number for it (`vendor`, `sku`), and with the product's page as its
`url`. Naming a product asks the site's model search for its files, so the files
are always the site's own; a catalogue for some countries only is empty to
anybody else, by the country PartCAD tells every plugin, and says why.

## The category tree, kept with the catalogue

A catalogue of thousands of products is a category tree, and it is kept as a
file (`index`): the site's categories that have products with 3D
models, each such product in **one** of them only - the category the site files
it under - with what it is ordered by, its page, and its model's files or
formats. A child package is a category; listing one asks the site nothing, and
neither does a search, which is answered from the file. Without an index a
catalogue is flat: it lists nothing, and names and finds any code the model
search knows.

**This package holds nothing of any manufacturer.** The tree is kept in the
package of the catalogue. An enrich's plugin runs in the package that declares
the plugin - this one - where a file of the package that enriches it is not
there to read, so that package names its tree by the URL it is published at
(its repository's raw file, on `main`), which the plugin fetches and keeps for
a day. (A file in this package's own directory is read too, for a catalogue
declared beside the plugin.)

A tree is written once, and again when the site's range changes, into the
catalogue's package:

```shell
# A site whose catalogue is OCC's: its category tree, and every 3D model its search has.
python3 ../svc-commerce-sap/sap_commerce.py index partcad.yaml <repository> catalogs/<name>.json
```

That places each product code in the category of its product's page - asked
of `products/<code>`, else found by the site's product search as the product
whose name has a model number that begins the code (`HD` for `HD2-S1.5`, and
not `HDE`) - puts what it cannot place in `other`, and writes a line per
package and per part, so that a rebuilt tree is a diff to read (as every writer
of an index does: `sap_commerce.write_index`). A site whose
catalogue is not OCC's has a script of its own, in its package (SICK's
`tools/sick_index.py`).

## Products whose model is no part

A product whose 3D model PartCAD would not take as a part is left out of its
catalogue: a model that is two solids or more, or holds faces that belong to no
solid, an open solid, one OCCT finds invalid, or no solid at all - what
PartCAD's own judgement of every part it builds
(`wrapper_common.solid_problems`) finds, and one rule more, that a part is one
solid. The index says which, under `refused`, each with why, when it was found
and the part that was built:

```json
"refused": {
  "BRK200": {"checked": "2026-12-16", "part": "//pub/svc/commerce/maker/angles:BRK200", "reason": "its model is 2 solids, and a part is one"}
}
```

Such a product is in no listing and no search, and naming it is refused with
that reason. Rebuilding the index keeps the list. Nobody guesses at it:
`tools/check_parts.py` builds products with PartCAD - the `partcad` it runs
with - judges each, and adds the ones it refuses:

```shell
# From a checkout of partcad-index whose svc/commerce/partcad.yaml points the
# catalogue's package at its checkout ('type: local').
python3 tools/check_parts.py --root ../partcad-index --into ../svc-commerce-sick/catalogs/sick.json \
    --index ../svc-commerce-sick/catalogs/sick.json --package //pub/svc/commerce/sick/products --sample 100
```

`--codes` checks named products, `--sample` that many at random, and parts can
be named outright (`//pub/...:<code>`, or `@<file>` of them), into a list a
plugin of another kind reads (Simpson Strong-Tie's European range,
`refused.json`). A product that could not be built for any other reason - a
download that failed - is said and not refused. A refused product is not
served, so to check one again, take it out of the list first; take it out for
good once the site's model is right.

### Products whose model is several bodies: assemblies

A model of several solids is not refused for that alone. Many manufacturers
draw a product as several bodies - a sensor and its bracket, an encoder and its
flange - and such a product is an **assembly**: its model read as a `step`
assembly, which makes a part per component and per body, or an `ifc` one with
`bodies: parts`, each part held to being one solid on its own, and bought as one product by what the site
orders it by (`vendor`, `sku`). `tools/check_parts.py` reads every product it
refuses for being several solids that way, and where every part of it is one
solid records it under the index's `assemblies` instead:

```json
"assemblies": {
  "WL12-3P2431": {"checked": "2026-12-16", "components": 4, "part": "//pub/svc/commerce/sick/products/.../w12:WL12-3P2431"}
}
```

The catalogue then lists, finds and names it as an assembly (`pc ide view
//pub/svc/commerce/sick/products/...:WL12-3P2431` shows it, a part per body),
and naming it as a part says what it is. Rebuilding the index keeps the list. It
needs a PartCAD that makes a STEP product of several solids a part per solid
(partcad/partcad#1070); an older one reads the model as its file structures it,
a part per component, each component whole.

## Other sites

Of the manufacturers' sites looked at, two answer everything a catalogue needs
without a sign-in: strongtie.com through OCC, and sick.com through OCC and its
search. SCHUNK's and WAGO's sites are SAP Commerce with OCC closed to the
public, and Festo, Lapp, Phoenix Contact, Weidmüller, ifm, Parker, Eaton and
others turned automated requests away before saying what they run.

## Development

The tests run `sap_commerce.py` the way PartCAD does, against two sites made
up for them - one asked in OCC's syntax, answering a file per result, and one
asked for the text, answering a product per result with its files - and ask
nobody anything. Each catalogue's package tests the plugin as it enriches it,
against its own site. They need PartCAD's `plugin_models`, which they find in
an installed `partcad`, in `$PARTCAD_WRAPPERS`, or in a PartCAD checkout beside
this one:

```shell
$ pip install pytest pyyaml
$ python -m pytest tests
```

## License

Apache License 2.0; see [LICENSE](LICENSE). Nothing of any manufacturer's is in
this repository: the plugin fetches a catalogue's tree from the catalogue's
package, and the models from the manufacturer's site, when they are asked for.
