# 0011 – Configure the map on the device, not with build variants

Status: **Accepted** · 2026-11-29 (issue #81; device tests 2026-11-22 and 2026-11-23, PRs #82,
#84, #87)

## Context
Town use and mountain use want different maps: street names in town, a calm map in the
mountains. Two ways to get there (#81):

1. **Device-side configuration.** One base map plus a few transparent layers. The user
   combines them per activity profile on the Montana.
2. **Build-time variants.** One build per use: with or without street names, with
   device profiles (#78) for screen differences. Every combination is a build.

The Montana 700 stores a set of map settings per activity profile
(`Garmin/Profiles/<activity>.gpf`). These include which maps are switched off in Map Manager
(`ImgSelectName`), and zoom levels and text sizes per label category.

## Decision
**Configure on the device (option 1).** We build one base map, `lm-topo50.img`, with
everything in it: street names, the street search index and the road routing network. We do
not build variants with or without street names. Transparent layers stay for content that
needs a family of its own, today the snowmobile overlay (ADR-0004).

- **No street-name overlay (#77).** *Zoom Levels › Street Label = Off* already hides the NVDB
  street names per activity profile. Road numbers, place names and contour labels stay. The
  street search and the road network live in the base map (ADR-0010), so an overlay would
  only add a file.
- **The device settings are documented, not wrapped.** README and
  [device-testing.md](../device-testing.md) list what each profile setting does to our maps.
  Ready-made `.gpf` profiles are possible, but they are not adopted. They copy the device's own
  profile, depend on the firmware, and can only be written while another profile is active.
  They are revisited with #78 if a second Garmin model is supported.

## What the device settings control (Montana 700, firmware 25.70)

| Profile setting | Effect on our maps |
|---|---|
| *Map Manager* (`ImgSelectName`) | Maps switched off, per profile; the snowmobile overlay and the base map are toggled here |
| *Zoom Levels › Street Label = Off* | Hides NVDB street names; road numbers, place names and contour labels stay |
| *Text Size › Street Label* | No visible effect (TYP `SmallFont` wins); there is no *None* |
| *Zoom Levels › Map Points = Off* | Hides POI symbols; their names are never drawn |
| *Zoom Levels › Land Cover = Off* | Hides land polygons and their labels; lakes stay |
| *Text Size › Land Cover = None* | Hides land-cover labels **and contour labels** |
| *Detail* | The only setting that moves place names and `0x28xx` label points |

## Consequences
- One Sweden build per release. The style is a single compromise between town and mountain
  use. The street-name font stays small (ADR-0007, #71).
- #77 is closed. #78 (device profiles) is still about screen-dependent style values for
  other models, and its profile-file idea follows the limits above. #80 (discreet small-place
  names) is a style question, not a configuration question, and is not affected.
- The active profile cannot be changed from the computer. The device writes it back from
  memory when USB connects and when the profile changes.

## Evidence
[device-testing.md](../device-testing.md): "street names switched off per activity profile"
(2026-11-22), "what *Map Points* and *Land Cover* control" and "activity profiles written
from the computer" (2026-11-23).
