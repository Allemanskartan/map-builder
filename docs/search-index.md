# Search index for the website

`build --products search` writes a static index of place and street names to `<out>/web/search/`.
The site's search field reads it straight from object storage, and no server runs
(allemanskartan.se ADR-0001, issue Allemanskartan/allemanskartan.se#14). `--web` builds it together
with the tiles.

```bash
uv run allemanskartan build --region sweden --products search \
  --nvdb-dir ~/.cache/allemanskartan/nvdb/sverige6 --out dist/web
```

It needs the Topografi 50 `text` theme in `--gpkg-dir` and the SCB municipality boundaries
(`--admin-index`, default `<cache>/admin-index.zip`). The streets come from `--nvdb-dir`. Without
NVDB the index has place names only, and the build says so.

## What is in it

| Kind | Source | Count (Sweden, 2026-12-05) |
|---|---|---:|
| `tatort` | Topografi 50 text, *Tätort* | 1,937 |
| `ort` | *Bebyggelse* | 150,061 |
| `vatten` | *Hydrografi* | 103,310 |
| `terrang` | *Terrängnamn* | 146,374 |
| `natur` | *Skyddad natur* | 2,405 |
| `kyrka` | *Kyrka* | 1,829 |
| `anlaggning` | *Anläggningsområde/Byggnadsanläggning* | 594 |
| `kultur` | *Kulturhistorisk lämning* | 880 |
| `gata` | NVDB *Gatunamn* | 170,902 |
| `vag` | NVDB *Övrigt vägnamn* | 74,266 |

- **Places** are the names (`texttyp = 'N'`) of `textpunkt` and `textlinje`. Notes such as
  *Naturreservat*, *Skola* or *Ruskmarkering* (`texttyp = 'U'`) are left out.
- **One hit per feature.** A name is often printed several times, or in parts. Labels with the
  same name and kind are joined when they are close: within 3 km for small text, up to 50 km for
  the largest (Skagerrak, Storsjön). The hit is placed at the label with the largest text.
- **Streets** are grouped by name and municipality. Lines more than 1 km from the rest of the group
  start a new hit, so a *Kyrkvägen* in each village stays apart. The hit is placed on the street,
  at the point nearest to the middle of its extent. Names in capitals are written as names.
  Property designations such as *Gunnetorp 8:1* are left out.
- **Municipality.** Streets take NVDB's. A place takes the SCB municipality it lies in, or the
  nearest one within 15 km, for a label in a large lake or on a skerry.
- **No house numbers**: there is no open source (#101).

## Format

All files are UTF-8 JSON without spaces.

`index.json`:

```json
{
  "version": 1,
  "built": "2026-12-05",
  "sources": {"topografi50": "2026-10-16", "nvdb": ["2026-11-17"]},
  "municipalities": ["Ale", "Alingsås", "…"],
  "files": {"a": 1, "aa": 0, "ab": 1, "abb": 0, "…": 0}
}
```

`files` lists every prefix file. `1` marks a prefix that was split by the next letter, and `0` a
file that holds every hit under its prefix.

`<prefix>.json` is a list of hits:

```text
[name, kind, municipality, lon, lat, rank, [west, south, east, north]?]
```

- `municipality` is an index into `municipalities`, or `-1`.
- `lon` and `lat` are WGS84 with 5 decimals (about 1 m).
- `rank` is Topografi 50's text size class (1–10). Streets are 3. Sort by it: a bigger number is a
  more important place.
- The extent is there only when the hit is larger than 500 m. Fit the map to it.

### The pack

`pack.txt` holds the same files once more, in one file, for an app that keeps the whole index for
use without a network (Allemanskartan/allemanskartan.se#76). Fetching about 6,900 small files one by
one takes minutes on a phone, while one file is a single download. Each line is a file name, a tab,
and that file's JSON exactly as written. `index.json` comes first. JSON has no raw newlines, so the
app splits the lines and keeps each text as it is, without parsing it.

`pack()` writes it for an index that is already built, for example one copied back from the
bucket:

```bash
uv run python -c "from pathlib import Path; from allemanskartan.search import pack; print(pack(Path('dist/web/search')))"
```

## Keys and how the site searches

A hit's **keys** are its name folded, and the name from each later word on, so *Stora Tobaksskär*
is found by `sto…` and by `tob…`. A later word that ends more than 100 names (*väg*,
*naturreservat*) is not a key.

**Folding**: lower case, then `ø→o`, `æ→ae`, `œ→oe`, `ß→ss`, `đ→d`, `ŋ→n`, `ŧ→t`, `ł→l`, `þ→th`;
then Unicode NFKD, and keep only `a–z` and `0–9`. *Åre* → `are`, *S:t Eriks väg* → `steriksvag`.
The site must fold the query in the same way (`search.fold` is the reference).

To search for a query `q`:

1. Fold it. Find the longest prefix of `q` that is in `files`.
2. If that prefix is split (`1`) and `q` is longer than it, nothing starts with `q`. Otherwise
   load `<prefix>.json`.
3. Keep the hits that have a key starting with `q`. Show exact matches first, then by `rank`.

A file is split when it would be larger than 64 kB. Its own file then holds the hits whose key is
exactly the prefix and the 30 best of the rest, for a short query such as `s` or `st`. No file
is split deeper than 8 letters.

## Size

Sweden, built 2026-12-05 from Topografi 50 of 2026-10-16 and NVDB of 2026-11-17:

| | |
|---|---:|
| Hits | 652,558 |
| Keys | 710,637 |
| Files | 6,916 |
| Size | 39.1 MB, 13.0 MB with gzip |
| Largest file | 64 kB |
| Build | 26 s, 1.5 GB memory |

A search loads `index.json` (65 kB, once) and one file of at most 64 kB. `pack.txt` is about the size
of all the files together, 39 MB, or about 13 MB with gzip.
