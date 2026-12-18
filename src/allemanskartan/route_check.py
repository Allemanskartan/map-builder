"""Offline regression probes on the published routing files (#222)."""

import argparse
import json
import struct
from pathlib import Path

import numpy as np
from shapely import LineString, Point

from .foot_check import PROBES, Network, shortest, varints
from .tools import sha256_file


class Car:
    def __init__(self, folder):
        data = (folder / "car-graph.bin").read_bytes()
        magic, version, n, m, bans, _ = struct.unpack_from("<6I", data)
        if (magic, version) != (0x47434B41, 1) or len(data) != 28 + 12 * n + 9 * m + 8 * bans:
            raise ValueError("Invalid car graph header")
        self.xy = np.frombuffer(data, "<i4", 2 * n, 24).reshape(2, n)
        values = np.frombuffer(data, "<u4", n + 1 + 2 * m + 2 * bans, 24 + 8 * n)
        self.first, self.head, self.time, pairs = np.split(
            values, [n + 1, n + 1 + m, n + 1 + 2 * m]
        )
        if (
            self.first[0]
            or self.first[-1] != m
            or np.any(self.first[1:] < self.first[:-1])
            or np.any(self.head >= n)
            or np.any(pairs >= m)
        ):
            raise ValueError("Invalid car arc references")
        self.bans = set(map(tuple, pairs.reshape(-1, 2)))
        self.via = {int(self.head[a]) for a, _ in self.bans}
        self.flags = np.frombuffer(data, "u1", m, len(data) - m)
        shape = (folder / "car-shape.bin").read_bytes()
        magic, version, count, c, d, _ = struct.unpack_from("<6I", shape)
        if (magic, version, count) != (0x53434B41, 1, m) or len(shape) != 24 + c + d:
            raise ValueError("Invalid car shape header")
        lengths = np.fromiter(varints(shape[24 : 24 + c]), dtype=np.int64)
        self.offset = np.cumsum(np.r_[0, lengths])
        if len(lengths) != m or self.offset[-1] != d:
            raise ValueError("Invalid shape offsets")
        self.shape = shape[24 + c :]

    def snap(self, lat, lon):
        return int(
            np.argmin(
                (self.xy[0] - lat * 1e6) ** 2
                + ((self.xy[1] - lon * 1e6) * np.cos(np.radians(lat))) ** 2
            )
        )

    def geometry(self, u, a):
        v = int(self.head[a])
        if self.flags[a] & 4:
            u, v = v, u
            a = next(i for i in range(self.first[u], self.first[u + 1]) if self.head[i] == v)
        raw = self.shape[self.offset[a] : self.offset[a + 1]]
        delta = np.array([(x >> 1) ^ -(x & 1) for x in varints(raw)], dtype=np.int64).reshape(-1, 2)
        points = (
            np.vstack([self.xy[:, u], self.xy[:, u] + delta.cumsum(axis=0), self.xy[:, v]]) / 1e6
        )
        return points

    def metres(self, u, a):
        points = self.geometry(u, a)
        dy, dx = np.diff(points, axis=0).T
        return float(111195 * np.hypot(dy, dx * np.cos(np.radians(points[:-1, 0]))).sum())

    def route(self, start, end):
        trip = shortest(self, start, end, self.time)
        if trip is None:
            return None
        u = start
        distance = 0
        for a in trip[1]:
            distance += self.metres(u, a)
            u = int(self.head[a])
        return distance


# Distances in metres, latitude then longitude. See docs/route-check.md.
FOOT = {
    "Stockholm-Uppsala": (71194, 71598),
    "Taby-Nasbypark": (2528, 2583),
    "Uppsala-Ultuna": (5082, 5119),
    "Hemavan-Syterstugan": (23105, 23107),
}
CARS = [
    ("Taby-Nasbypark", (59.4439, 18.0687), (59.430435, 18.095920), 4051),
    ("R1-Taby-Sodertalje", (59.4439, 18.0687), (59.1955, 17.6253), 48733),
    ("R2-Vasteras-Orebro", (59.6085, 16.5507), (59.2683, 15.2125), 96487),
    ("R3-Orebro-Norrkoping", (59.2683, 15.2125), (58.5877, 16.1924), 115065),
    ("R4-Sodertalje-Taby", (59.1955, 17.6253), (59.4439, 18.0687), 49213),
    ("Hagbyvagen", (59.474736, 18.019198), (59.472854, 18.021333), 319),
    ("Sandavagen", (59.511784, 17.949031), (59.513427, 17.931139), 1346),
    ("T1", (59.401084, 18.028909), (59.401495, 18.027590), 169),
    ("T2", (59.414047, 18.039908), (59.415033, 18.040296), 112),
    ("T3", (59.425338, 18.037524), (59.426495, 18.041256), 549),
    ("E12-Syterbacken", (65.8165, 15.0905), (65.84557, 15.04146), 3933),
    ("Stockholm-Uppsala", (59.330, 18.058), (59.858, 17.646), 70058),
    ("Uppsala-Ultuna", (59.858, 17.646), (59.819103, 17.650987), 6165),
]


def restricted(car, start, end):
    return any(
        (i, j) in car.bans
        for i in range(car.first[start], car.first[start + 1])
        for j in range(car.first[car.head[i]], car.first[car.head[i] + 1])
        if car.head[j] == end
    )


def closed_loop(car):
    # T2's old approach is now closed to motor traffic. Check the actual geometry,
    # including shape-only points, as the nearest routable node is on a different road.
    target = np.array([59.414310, 18.040706])
    scale = np.array([111195, 111195 * np.cos(np.radians(target[0]))])
    nearby = np.flatnonzero(
        (abs(car.xy[0] - 59414310) < 5000) & (abs(car.xy[1] - 18040706) < 10000)
    )
    for u in nearby:
        for i in range(car.first[u], car.first[u + 1]):
            line = LineString((car.geometry(u, i) - target) * scale)
            if line.distance(Point(0, 0)) < 10:
                return False
    return True


def result(name, mode, expected, actual, **checks):
    tolerance = 0.1 if mode == "car" else 0.05
    passed = (
        actual is not None
        and abs(actual - expected) <= expected * tolerance
        and all(checks.values())
    )
    return dict(
        name=name,
        mode=mode,
        expected_m=expected,
        tolerance=tolerance,
        actual_m=None if actual is None else round(actual, 1),
        checks=checks,
        passed=bool(passed),
    )


def car_cases(car):
    for name, p, q, expected in CARS:
        a, b = car.snap(*p), car.snap(*q)
        checks = {}
        if name in ("T1", "T3"):
            checks["turn_banned"] = restricted(car, a, b)
        if name == "T2":
            checks["approach_closed"] = closed_loop(car)
        yield result(name, "car", expected, car.route(a, b), **checks)
        if name in ("Hagbyvagen", "Sandavagen"):
            yield result(name + "-reverse", "car", expected, car.route(b, a))


def foot_cases(net):
    starts = [r["arc"] for r in net.blocks]
    for name, p, q in PROBES:
        for mode, label in [(1, "walk"), (2, "bike")]:
            trip = net.route(net.snap(*p, mode), net.snap(*q, mode), mode)
            checks = {}
            if name == "Stockholm-Uppsala":
                checks["crosses_blocks"] = bool(
                    trip and len(set(np.searchsorted(starts, trip[1], side="right"))) > 1
                )
            yield result(
                name, label, FOOT[name][mode - 1], trip[0] / 10 if trip else None, **checks
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "web", type=Path, help="national web output containing both graph directories"
    )
    web = parser.parse_args().web
    sources = {}
    for key in ("car-graph", "foot-graph"):
        meta = json.loads((web / key / (key + ".json")).read_text())
        sources[key] = meta["sources"]
    if sources["car-graph"]["nvdb"] != sources["foot-graph"]["nvdb"]:
        parser.error("Different NVDB dates")
    if sources["foot-graph"].get("region") != "sweden":
        parser.error("Use a joined Sweden graph")
    hashes = {f: sha256_file(web / "car-graph" / f) for f in ("car-graph.bin", "car-shape.bin")}
    hashes["foot-graph.json"] = sha256_file(web / "foot-graph" / "foot-graph.json")
    cases = list(car_cases(Car(web / "car-graph")))
    cases.extend(foot_cases(Network(web / "foot-graph")))
    print(json.dumps(dict(sources=sources, sha256=hashes, cases=cases), indent=2))
    return int(any(not row["passed"] for row in cases))


if __name__ == "__main__":
    raise SystemExit(main())
