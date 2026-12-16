# SAP Commerce catalogues for PartCAD

`//pub/svc/commerce/sap`: the catalogues of manufacturers whose sites are built
on SAP Commerce, as PartCAD parts - a part per product code, built from the
product's own 3D model, by the manufacturer's own categories, and ordered by
what the manufacturer orders it by.

| Catalogue                                   | Declared in                              | Products with 3D models | Categories |
|---------------------------------------------|------------------------------------------|-------------------------|------------|
| `//pub/svc/commerce/sap/sick`               | this package (`sick`)                    | 36,649 (STEP, IGES)     | 570        |
| `//pub/svc/commerce/simpson-strong-tie/us`  | [Simpson Strong-Tie's package](https://github.com/partcad/svc-commerce-simpson-strong-tie) (`strongtie_us`) | 3,620 (IFC, STL) | 161 |

## Usage

```shell
pc list packages //pub/svc/commerce/sap/sick
pc list parts //pub/svc/commerce/sap/sick/detection-sensors/photoelectric-sensors/w12
pc search parts -P //pub/svc/commerce/sap/sick -k WL12-3P2431
pc info //pub/svc/commerce/sap/sick/detection-sensors/photoelectric-sensors/w12:WL12-3P2431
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
each catalogue is an `enrich` of it, in this package or in another one. A value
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
| `index` | the file here that keeps the tree | `catalogs/strongtie-us.json` | `catalogs/sick.json` |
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

## The category tree, kept here

A catalogue of thousands of products is a category tree, and it is kept in this
package, in `catalogs/`: the site's categories that have products with 3D
models, each such product in **one** of them only - the category the site files
it under - with what it is ordered by, its page, and its model's files or
formats. A child package is a category; listing one asks the site nothing, and
neither does a search, which is answered from the file. Without an index a
catalogue is flat: it lists nothing, and names and finds any code the model
search knows.

An index is written once, and again when the site's range changes:

```shell
# A site whose catalogue is OCC's: its category tree, and every 3D model its search has.
python3 sap_commerce.py index ../svc-commerce-simpson-strong-tie/partcad.yaml strongtie_us
# SICK, whose catalogue is its FactFinder search: every current variant with a CAD download.
python3 tools/sick_index.py
```

The first places each product code in the category of its product's page -
asked of `products/<code>`, else found by the site's product search as the
product whose name has a model number that begins the code (`HDU` for
`HDU2-SDS2.5`) - and puts what it cannot place in `other`. Both write a line per
package and per part, so that a rebuilt index is a diff to read.

## SICK

`//pub/svc/commerce/sap/sick` is SICK's catalogue: its current products that
have a 3D model, by SICK's own categories - `detection-sensors`,
`safety`, `motion-control-sensors`, `lidar-and-radar-sensors` and seven more,
down to the product family (`detection-sensors/photoelectric-sensors/w12`) -
each a part by its type code (`WL12-3P2431`), ordered by SICK's part number
(`sku: 1041436`), and built from SICK's STEP model of it, or its IGES model
where it has no STEP one.

sick.com is built on SAP Commerce, but its OCC API answers a product by its
code and nothing else: its catalogue, its search and its downloads are a
FactFinder search (`/api/fact-finder/search/enUS-sick`), which its pages ask
in the browser. A product's CAD files are one download record of that search,
named `<type code> | <part number>`, listing its files on sick.com - STEP,
IGES, SolidWorks, Parasolid, SAT, DXF - which download without a sign-in. Of
SICK's 56,720 current variants, 37,189 have such a record; `tools/sick_index.py`
reads them all at four seconds a page, as sick.com's robots.txt asks, and keeps
36,649 (the rest have a type code a part's name cannot hold, or repeat one).
SICK sells everywhere, so the catalogue is for everybody.

## Other sites

Of the manufacturers' sites looked at, two answer everything a catalogue needs
without a sign-in: strongtie.com through OCC, and sick.com through OCC and its
search. SCHUNK's and WAGO's sites are SAP Commerce with OCC closed to the
public, and Festo, Lapp, Phoenix Contact, Weidmüller, ifm, Parker, Eaton and
others turned automated requests away before saying what they run.

## Development

The tests run `sap_commerce.py` the way PartCAD does, against sites made up in
the shape strongtie.com's OCC API and sick.com's search answer in, and ask
neither for anything; they also hold every index in `catalogs/` to its shape.
They need PartCAD's `plugin_models`, which they find in an installed `partcad`,
in `$PARTCAD_WRAPPERS`, or in a PartCAD checkout beside this one:

```shell
$ pip install pytest pyyaml
$ python -m pytest tests
$ STRONGTIE_LIVE=1 SICK_LIVE=1 python -m pytest tests   # and against strongtie.com and sick.com
```

## License

Apache License 2.0; see [LICENSE](LICENSE). The models are the manufacturers':
nothing of theirs is in this repository but the names of their products and
categories, in `catalogs/`, and the plugin fetches the models when a part is
built.
