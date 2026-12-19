"""Compare the decoded Garmin maps produced by overview234.py."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from allemanskartan.verify import decode


def inspect(path):
    # Compare one tile at a time. Only the family prefix of each ID may vary.
    tiles = {}
    features = []
    routing = None
    overview = Counter()
    current = None
    total = 0

    def finish():
        if current in tiles:
            raise ValueError(f"{path}: repeated tile {current}")
        digest = hashlib.sha256()
        for item in sorted(features):
            digest.update(item)
        tiles[current] = (len(features), digest.digest(), routing)
        features.clear()

    for feature in decode(path, tiles=True):
        props = feature["properties"]
        number = props.pop("tile")[-4:]
        if current != number:
            if current is not None:
                finish()
            current = number
            routing = None
        if feature["type"] == "Tile":
            routing = (props["route_centres"], props["restrictions"])
        elif props["level"] == 6:
            overview[props["kind"], props["type"]] += 1
            # The original motorway rules can retain NET references (E4/E20).
            # Only the replacement geometry and minimal control must lack these.
            if props.get("road") and (
                path.stem in ("ak234-roads", "ak234-minimal", "ak234-clear", "ak234-green")
                or props["type"] not in ("0x1", "0x2")
            ):
                raise ValueError(f"{path}: unexpected routable overview line")
        else:
            features.append(hashlib.sha256(json.dumps(feature, sort_keys=True).encode()).digest())
            total += 1
    if not total or not overview:
        raise ValueError(f"{path}: expected detail and overview data")
    finish()
    print(path.name, len(tiles), "tiles", total, "detail features", overview)
    return tiles, overview


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pan", action="store_true")
    group.add_argument(
        "--refine-from", type=Path, help="Compare clear and green against pan control"
    )
    args = parser.parse_args()
    if args.refine_from:
        baseline, _ = inspect(args.refine_from / "ak234-control.img")
        modes = ("clear", "green")
    else:
        baseline, _ = inspect(args.folder / "ak234-control.img")
        modes = ("roads", "minimal") if args.pan else ("towns", "water", "roads")
    differences = {}
    for mode in modes:
        detail, counts = inspect(args.folder / f"ak234-{mode}.img")
        if detail != baseline:
            differences[mode] = sorted(
                k for k in baseline.keys() | detail.keys() if baseline.get(k) != detail.get(k)
            )
        if mode == "minimal" and any(
            kind != "point" and (kind, code) != ("polygon", "0x4b") for kind, code in counts
        ):
            raise ValueError(f"Unexpected minimal overview content: {counts}")
    if differences:
        raise ValueError(f"Tile layout, detail features or routing counts changed: {differences}")


if __name__ == "__main__":
    main()
