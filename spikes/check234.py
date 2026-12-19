"""Compare the four decoded Garmin maps produced by overview234.py."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from allemanskartan.verify import decode


def inspect(path):
    features = []
    routing = []
    overview = Counter()
    for feature in decode(path, tiles=True):
        props = feature["properties"]
        props.pop("tile")
        if feature["type"] == "Tile":
            routing.append((props["route_centres"], props["restrictions"]))
        elif props["level"] == 6:
            overview[props["kind"], props["type"]] += 1
            if props.get("road"):
                raise ValueError(f"{path}: unexpected routable overview line")
        else:
            features.append(hashlib.sha256(json.dumps(feature, sort_keys=True).encode()).digest())
    if not features or not overview:
        raise ValueError(f"{path}: expected detail and overview data")
    print(path.name, len(features), routing, overview)
    return sorted(features), sorted(routing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    baseline = inspect(folder / "ak234-control.img")
    for mode in ("towns", "water", "roads"):
        if inspect(folder / f"ak234-{mode}.img") != baseline:
            raise ValueError(f"{mode}: detail features or routing counts changed")


if __name__ == "__main__":
    main()
