# Tag schema (version 9)

The converter (stage S1, `allemanskartan.convert`) writes Topografi 50 as OSM PBF. The OSM tags
only re-encode Lantmäteriet's own data ([ADR-0003](adr/0003-style-independent-intermediate-and-cache.md));
every presentation decision is made in the mkgmap style. The schema version is written to
the PBF header as `lm:tag-schema`.

## Files and ids

- One file per theme: `<theme>.osm.pbf` (13 Topografi 50 themes, see `THEME_LAYERS` in
  `convert.py`, and `nvdb_vagnat` for the [NVDB road network](#nvdb-road-network-nvdb_vagnat)).
- Ids are positive and ascending per object type. Theme number *i* (0-based, fixed order)
  uses ids in `[(i + 1)·10⁹, (i + 2)·10⁹)` (10¹⁰ before v0.8; Planetiler needs ids below
  2·10¹⁰), so all theme files can be given to splitter
  together without collisions. Every region starts at the same ids: a build of several regions
  splits each on its own, and the web vector stage moves the later regions' ids up within their
  ranges before it merges them (`webgen.merge_pbf`).
- Order inside a file: all nodes, then ways, then relations.
- Nodes are not shared between features (no topology). Routing will need node sharing for
  road layers (issue #28).

## Geometry

| Lantmäteriet | OSM |
|---|---|
| POINT | tagged node |
| MULTILINESTRING | one tagged way per part |
| MULTIPOLYGON without holes | one tagged closed way per part |
| MULTIPOLYGON part with holes | `type=multipolygon` relation (tags on the relation) with untagged `outer`/`inner` ways |

Coordinates: EPSG:3006 → EPSG:4326 with PROJ, stored at 10⁻⁷° (≈ 1 cm). Features are
selected by the GeoPackage R-tree; geometries are **not** clipped to the region.

## Tags

| Tag | Source | Notes |
|---|---|---|
| `lm:l` | table name, e.g. `ovrig_vag` | always present |
| `lm:t` | `objekttypnr` | present on every table that has object types (not `textpunkt`, `textlinje`, `hojdkurvstext`) |
| `lm:<column>` | every other attribute | column name ASCII-folded (`alternativt_manér` → `lm:alternativt_maner`) |
| `name` | `textstrang` | text layers |
| `ele` | `hojdvarde` | contours and spot heights |
| `ref` | `vardvagnummer` | road number |
| `lm:kommun`, `lm:lan` | Municipality and county of the street (only with `--nvdb-dir` and an `nvdb extract` with KommunLanReg) | on named `vaglinje` pieces, from the nearest NVDB name line of that name. The style sets `mkgmap:city`/`mkgmap:region` from them for the address search (#72). |
| `lm:gatunamn_nvdb` | Trafikverket NVDB street name (only with `--nvdb-dir`) | on `vaglinje` ways matched to an NVDB name line ([street names](street-names.md#implementation-issue-60)). Not a Lantmäteriet attribute. A road segment where the name changes is split into one way per name; the pieces keep all other tags. |
| `lm:textdelnr` | `textdelnr`, corrected | `2` on the second half of a split name that Lantmäteriet left unnumbered (30 names in Sweden: "Täby prästgårds" and "naturreservat" both have part 0 and the full name). |
| `lm:i_bebyggelse` | derived: the point lies in built-up land cover (`mark` 2636–2639) | `yes` on `textpunkt` inside sluten, hög, låg or industri- och handelsbebyggelse in the same region. Lets styles thin place names in towns harder than in the countryside (#16). |
| `lm:route` | derived: replaced by the NVDB road network (#113, only with `--nvdb-dir` and the network) | `no` on Topografi 50 roads that NVDB covers and on cycle and park paths along NVDB's cycle and foot networks: drawn as before, not routable. See [joins](#joins-to-the-topografi-50-paths). |
| `lm:ov` | derived overview geometry | `yes` on the merged shape and `detail` on the source fragments it replaces at overview resolution. Untagged features use their source geometry at every supported level. |

Not carried: `fid`, `geom`, `objektidentitet`, `skapad`, `objekttyp` (redundant with `lm:t`).

Values: floats with no fraction are written as integers, other floats with at most two
decimals. Dropped values: empty, `Ingen information`, and `0` for `rotation`/`textriktning`.

> **A missing tag means "no information".** In particular, a winter trail (1847/1848)
> without `lm:skoterkorning_tillaten` has the value *Ingen information*; styles must handle
> that case explicitly.

For lake polygons (`mark`, type 2632), the converter can dissolve fragments
with the same `vattenytaid` within the selected region. A merged feature is added
only when the union is valid and reduces the number of polygon parts. It retains
the water-body identifier, holes and shoreline geometry. The default style uses
the merged geometry at resolution 20 and source fragments at the other levels.

For coniferous and mixed forest (`mark`, type 2645), the converter also joins
adjacent source polygons that share an edge across a 10 km source-grid line.
It works in aligned 50 km blocks, with joins confined to each block. The union
preserves clearings, water and other holes in the source forest. The default
style uses it at resolution 20.

Schema history: 12 adds the posted limit per direction `lm:hastighet_fram`, `lm:hastighet_bak` and their `_villkor` (#200); 11 drops known NVDB errors listed in `nvdb_corrections` (#199); 10 adds `lm:hinder` and closes the NVDB car network at road barriers (#201); 9 adds web town names; 8 adds `ref`, `junction`, `lm:stangd` and walking-pace `maxspeed` to the NVDB road network (#140–#143); 7 adds the NVDB road network theme `nvdb_vagnat` (#112), `lm:route` and `nvdb_anslutning` (#113); 6 adds `lm:kommun` and `lm:lan` (#72); 5 adds `lm:i_bebyggelse` (#16); 4 adds `lm:gatunamn_nvdb` (issue #60); 3 adds `lm:ov`.

## NVDB road network (`nvdb_vagnat`)

With `--nvdb-dir` and an `nvdb extract` that holds the routing network
(`allemanskartan.nvdb_network`), the converter writes Trafikverket's NVDB road network as its own
theme (`allemanskartan.roadnet`, #112). It is the road routing network of the target picture in
[ADR-0009](adr/0009-no-car-routing-on-topografi-50.md); Topografi 50 roads stay the drawn
roads. Unlike the Topografi 50 themes it has topology:

- One way per NVDB link piece, in link-sequence direction, split where the tags change.
  Ways share a node exactly where NVDB has a network node, so bridges, underpasses and
  tunnels have no junction.
- A link outside the NVDB road traffic networks (no `Vagtrafiknat`) is left out.
- For a named region the ways that touch it are kept whole.
- Turn bans for all vehicles at all times become `type=restriction` relations
  (`from` way, `via` node, `to` way). The type (`no_left_turn`, `no_right_turn`,
  `no_straight_on`, `no_u_turn`) comes from the turn angle (≤ 45° straight on, ≥ 150°
  U-turn), because mkgmap drops a restriction whose type does not match the angle.
  Vehicles the ban does not apply to go in `except` (`bus`, `bicycle`, `moped`, `psv`, `taxi`,
  `delivery`). Time-limited and vehicle-specific bans are left out.
- Time-limited one-way rules are left out.

| Tag | Source | Notes |
|---|---|---|
| `lm:l` | `nvdb_vag` | always present |
| `lm:net` | `Vagtrafiknat.Nattyp` | `bil` (bilnät), `cykel` (cykelnät) or `gang` (gångnät); bilnät wins where a piece is in several |
| `oneway` | `ForbjudenFardriktning.DIRECTION` | `-1` when travel along the link sequence is forbidden (`Med`), `yes` when against it (`Mot`) |
| `maxspeed` | `Hastighetsgrans.Hogsta_tillatna_hastighet`, `Gagata`, `Gangfartsomrade`, `ForbudTrafik` | km/h, the lower limit of the two directions; `gångfart` (walking pace) is 5, and so are pedestrian streets, walking-pace zones and roads banned to through traffic (#141), except the NVDB rows that `nvdb_corrections` lists as errors (#199); absent for `varierande` |
| `lm:hastighet_fram`, `lm:hastighet_bak` | `Hastighetsgrans.Hogsta_tillatna_hastighet`, `DIRECTION` | the posted limit along the way and against it (#200): km/h, `gångfart`, `varierande`, or `konflikt` where the rows for that direction disagree; absent where there is no row. Unlike `maxspeed`, no penalty changes it |
| `lm:hastighet_fram_villkor`, `lm:hastighet_bak_villkor` | `Hastighetsgrans.Avvikande_hastighet__Hogsta_tillatna_hastighet1` (FileGDB `Hogst_432_795`) | `yes` where a deviating limit applies at certain times or for certain vehicles (#200) |
| `lm:klass` | `FunkVagklass.Klass` | functional road class 0 (most important) – 9 |
| `lm:motorvag` | `Motorvag`, `Motortrafikled` | `motorvag` or `motortrafikled` |
| `name` | `Gatunamn.Namn`, `Vagnummer` | street name; the road number where there is none, and on motorways and motortrafikleder (#143) |
| `ref` | `Vagnummer.Europavag`, `.Huvudnummer` | road number (`E18`, `262`) where it names the way; host numbers only, not on ramps (`Lankroll` = `Gren`) |
| `junction` | `Cirkulationsplats` | `roundabout` (#142); drawn as Garmin's roundabout type 0x0c |
| `lm:ramp` | `Vagnummer.Lankroll` | `yes` on ramps (`Gren`) of numbered roads (#143); drawn as Garmin's ramp type 0x09 |
| `lm:stangd` | `ForbudTrafik.Galler_fordon1`, `.DIRECTION` | `fordon` (all vehicles) or `motorfordon` (motor vehicles): a permanent ban in both directions, not only on through traffic (#140); a ban on all vehicles in one direction is `oneway` instead |
| `lm:hinder` | `Vaghinder.Hindertyp`, `.MEASURE` | the barrier type on a piece of about 4 m of the car network around a barrier that stops cars (#201): `låst grind eller bom`, `ej öppningsbar grind eller cykelfålla`, `pollare`, `betonghinder`, `stenhinder` or `spårviddshinder`. The piece also gets `lm:stangd=motorfordon` (unless already `fordon`), so walking and cycling pass. `eftergivlig grind` and `övrigt` stay open; `Passerbar_bredd` is not used |
| `lm:farja` | `Farjeled` | `yes` on ferry routes |
| `lm:bro` | `Bro_och_tunnel.Konstruktion` | `tunnel`, `underfart`, `överfart` or `överfart och underfart` |
| `lm:kommun`, `lm:lan` | `KommunLanReg.Kommunnamn`, `.Lansnamn` | municipality and county, for the address search |

### Joins to the Topografi 50 paths

The kommunikation theme and the NVDB road network are converted in one job (`network.py`,
#113), so the paths and trails of Topografi 50 route on to the NVDB roads:

- A Topografi 50 road is replaced by NVDB (`lm:route=no`) when at least half of it lies
  within 15 m of an NVDB way (points every 10 m). The rest stay routable for walking and
  cycling as a fallback – roads NVDB does not have (Täby 3 km, Storuman 14 km in its bbox),
  or roads in a county that the extract does not include.
- A cycle or park path (`ovrig_vag`/`cykelvaglinje` 1623, `ovrig_vag` 1842) along NVDB's
  cycle and foot networks is replaced the same way: NVDB has the same path.
- Where a routable line crosses an NVDB way at ground level, both get one shared node; not
  where the NVDB way is a bridge, underpass or tunnel (`lm:bro`) or the line is off ground
  level. A join at an NVDB vertex uses that NVDB node.
- A loose line end – not on another routable line – within 25 m of an NVDB way (not a
  bridge or tunnel) gets a connector to the nearest point on it: a way
  `lm:l=nvdb_anslutning` with no other tags.

The join nodes are written in `kommunikation.osm.pbf` (its shared junction nodes); the NVDB
ways and connectors in `nvdb_vagnat.osm.pbf` refer to them. splitter reads all theme files
as one data set, so a way may use a node of a file given before it (themes are given in
`THEME_LAYERS` order). `build-report.json` records the joins under
`junctions.nvdb` (crossings, grade-separated crossings, connectors, lines and km replaced,
fallback and doubled – counted in the region's bbox) and `road_network.join_nodes`.

## Example

```
way  lm:l=ovrig_vag  lm:t=1848  lm:skoterkorning_tillaten=Påbjuden  lm:vagutforande=Normal  lm:alternativt_maner=Nej
node lm:l=textpunkt  name=Staabrejohke  lm:textkategori=Hydrografi  lm:textstorleksklass=2  lm:textlage=1  lm:textriktning=22.18 …
way  lm:l=vaglinje  lm:t=1811  lm:gatunamn_nvdb=Kyrkvägen  lm:vagbredd=…
way  lm:l=hojdlinje  lm:t=2401  ele=625  lm:hojdvarde=625  lm:stodkurva=Ja
```

## Changing the schema

Bump `SCHEMA_VERSION` in `tags.py` whenever a tag's meaning or presence changes; the stage
cache (issue #25) uses it to invalidate converted data. Never reorder `THEME_LAYERS`.
