"""Portable inventory and baseline checks for completed build directories."""

import json
import re
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

from .tools import sha256_file

VERSION = 1
INDEX = {
    "offline": "manifest.json",
    "search": "index.json",
    "car-graph": "car-graph.json",
    "foot-graph": "foot-graph.json",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def inside(root, name):
    path = root / name
    if (
        Path(name).is_absolute()
        or ".." in Path(name).parts
        or not path.resolve().is_relative_to(root.resolve())
    ):
        raise ValueError(f"Outside delivery: {name}")
    return path


def record(root, path, expected=None):
    item = {
        "file": path.relative_to(root).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }
    if not item["bytes"] or any(
        item[k] != v for k, v in (expected or {}).items() if k in ("bytes", "sha256")
    ):
        raise ValueError(f"Inconsistent product: {item['file']}")
    return item


def references(key, index):
    if key == "offline":
        return [f for area in index["areas"] for f in area["files"]] + index["shared"]
    if key == "search":
        return [{"file": p + ".json"} for p in index["files"]] + [{"file": "pack.txt"}]
    if key == "car-graph":
        return [{"file": name, "bytes": size} for name, size in index["files"].items()]
    return [b[k] for b in index["blocks"] for k in ("graph", "shape")]


def product(root, folder, key, out, sources):
    metrics = {}
    if key in INDEX:
        directory = inside(folder, out.get("dir") or out["folder"])
        path = inside(directory, INDEX[key])
        index = load(path)
        fmt = index["version"]
        for field in ("topografi50", "nvdb"):
            value = index.get("sources", {}).get(field)
            if value is not None and value != sources[field]:
                raise ValueError(f"Inconsistent {field} in {key}")
        refs = references(key, index)
        if not refs:
            raise ValueError(f"Empty {key}")
        names = [ref["file"] for ref in refs]
        if len(set(names)) != len(names) or INDEX[key] in names:
            raise ValueError(f"Duplicate reference in {key}")
        files = [record(root, path)]
        files.extend(record(root, inside(directory, r["file"]), r) for r in refs)
        if key == "foot-graph":
            metrics["blocks"] = len(index["blocks"])
        if key == "offline":
            metrics["areas"] = len(index["areas"])
            if any(not area["files"] for area in index["areas"]):
                raise ValueError("Empty offline area")
            for area in index["areas"]:
                metrics["region." + area["id"] + ".bytes"] = sum(f["bytes"] for f in area["files"])
            if metrics["areas"] != out["areas"]:
                raise ValueError("Region count mismatch")
        if key.endswith("-graph") and sum(f["bytes"] for f in files[1:]) != out["bytes"]:
            raise ValueError(f"Graph size mismatch: {key}")
        if key == "search" and (
            len(files) - 1 != out["files"] or sum(f["bytes"] for f in files[:-1]) != out["bytes"]
        ):
            raise ValueError("Search index size or count mismatch")
    else:
        path = inside(folder, out["file"])
        files = [record(root, path, out)]
        if key == "style":
            style = load(path)
            fmt = style["version"]
            sheets = [(path.parent, style.get("sprite", "sprite"))]
            if "night" in out:
                night = inside(folder, out["night"])
                files.append(record(root, night))
                sheets.append((night.parent, load(night)["sprite"]))
            files.extend(
                record(root, inside(directory, name + suffix + ext))
                for directory, name in sheets
                for suffix in ("", "@2x")
                for ext in (".png", ".json")
            )
        elif key in ("vector", "terrain"):
            from .webgen import pmtiles_info

            info = pmtiles_info(path)
            fmt = 3
            metrics["tiles"] = info["addressed_tiles"]
        else:
            fmt = "garmin-img"
            metrics["tiles"] = out["tiles"]
    metrics.update(bytes=sum(f["bytes"] for f in files), files=len(files))
    return {"format": fmt, "files": files}, metrics


def measure(steps):
    result = {}
    for step in steps:
        name = step["name"]
        data = step["detail"]
        if name.startswith("convert:"):
            result[name + ".features"] = data["features"]
            data = data.get("road_network", {})
        elif name == "compile:topo50":
            data = data.get("routing_islands", {})
        elif name == "search":
            data = {"hits": data["hits"], **data.get("kinds", {})}
        elif name not in ("car-graph", "foot-graph"):
            continue
        result.update({name + "." + k: v for k, v in data.items() if type(v) in (float, int)})
    return result


def create(root, reports, revision, delivery, topografi50):
    if not re.fullmatch(r"[a-zA-Z0-9_.:-]+", delivery):
        raise ValueError("Use a delivery ID without a local path")
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Use the full builder commit SHA")
    sources = {"delivery": delivery, "topografi50": date.fromisoformat(topografi50).isoformat()}
    products, metrics, corrections = {}, {}, {}
    identity = None
    for report in reports:
        path = inside(root, report)
        data = load(path)
        current = {k: data[k] for k in ("allemanskartan", "regions", "dev", "tools")}
        current["regions"] = [
            {k: r[k] for k in ("id", "bbox_3006") if k in r} for r in current["regions"]
        ]
        if identity and current != identity:
            raise ValueError("Different versions, regions, development mode or tools")
        identity = current
        dates = data.get("nvdb", {}).get("betraktelsedatum", [])
        if data.get("missing_columns"):
            raise ValueError("Resolve missing columns before creating a delivery")
        if sources.setdefault("nvdb", dates) != dates:
            raise ValueError("Different NVDB deliveries")
        for key, out in data["outputs"].items():
            if key in products:
                raise ValueError(f"Duplicate product: {key}")
            products[key], values = product(root, path.parent, key, out, sources)
            metrics.update({key + "." + k: v for k, v in values.items()})
        for step in data["steps"]:
            if step["name"].startswith("convert:"):
                region = step["name"].removeprefix("convert:")
                audit = step["detail"].get("road_network", {}).get("nvdb_corrections")
                if audit is not None and corrections.setdefault(region, audit) != audit:
                    raise ValueError(f"Inconsistent NVDB corrections: {region}")
        for key, value in measure(data["steps"]).items():
            if metrics.setdefault(key, value) != value:
                raise ValueError(f"Inconsistent build metric: {key}")
    if not products:
        raise ValueError("No products")
    return dict(
        version=VERSION,
        revision=revision,
        sources=sources,
        **identity,
        products=products,
        metrics=metrics,
        **({"nvdb_corrections": corrections} if corrections else {}),
        checks=["declared references", "sizes", "sha256 inventory"],
    )


def verify(root, manifest):
    if manifest["version"] != VERSION or not manifest["products"]:
        raise ValueError("Unsupported or empty delivery")
    seen = set()
    for key, p in manifest["products"].items():
        if not p["files"] or len(p["files"]) != manifest["metrics"][key + ".files"]:
            raise ValueError(f"Invalid file count for {key}")
        if sum(item["bytes"] for item in p["files"]) != manifest["metrics"][key + ".bytes"]:
            raise ValueError(f"Invalid byte count for {key}")
        for item in p["files"]:
            name = item["file"]
            if name in seen or record(root, inside(root, name)) != item:
                raise ValueError(f"Duplicate or changed file: {name}")
            seen.add(name)


def correction_status(entry):
    if entry is None:
        return "not reported"
    return f"{entry['status']} (rows={entry['rows']}, #{entry['issue']})"


def compare(old, new, percent=5):
    if not 0 <= percent <= 100:
        raise ValueError("Threshold must be between 0 and 100")
    for key in ("version", "regions", "dev"):
        if old[key] != new[key] or old["version"] != VERSION:
            raise ValueError(f"Incompatible baseline: {key}")
    findings = []
    previous, current = (m.get("nvdb_corrections", {}) for m in (old, new))
    for region in sorted(previous.keys() | current.keys()):
        before, after = previous.get(region, {}), current.get(region, {})
        for rule in sorted(before.keys() | after.keys()):
            if before.get(rule) != after.get(rule):
                findings.append(
                    f"NVDB {region} {rule}: {correction_status(before.get(rule))} -> "
                    f"{correction_status(after.get(rule))}"
                )
    for key in sorted(old["products"].keys() | new["products"].keys()):
        if key not in old["products"] or key not in new["products"]:
            findings.append(f"Product set changed: {key}")
        elif old["products"][key]["format"] != new["products"][key]["format"]:
            findings.append(f"Format changed: {key}")
    for key in sorted(old["metrics"].keys() | new["metrics"].keys()):
        before, after = old["metrics"].get(key), new["metrics"].get(key)
        if before is None or after is None or abs(after - before) * 100 > abs(before) * percent:
            findings.append(f"{key}: {before} -> {after}")
    return findings


def save(root, manifest):
    with NamedTemporaryFile("w", dir=root, encoding="utf-8", delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(manifest, stream, sort_keys=True, indent=1, allow_nan=False)
            stream.write("\n")
            stream.flush()
            tmp.replace(root / "delivery.json")
        finally:
            tmp.unlink(missing_ok=True)
