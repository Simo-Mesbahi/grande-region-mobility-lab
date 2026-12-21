"""Scope and spatial matching based on the 2026 SIG-GR polygons."""
from __future__ import annotations

import json
import unicodedata
from collections import Counter

import shapely
from shapely.geometry import mapping, shape
from shapely.strtree import STRtree

from .sources import CACHE, CONFIG, download, sha


def normalize(value: str) -> str:
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return " ".join("".join(c.lower() if c.isalnum() else " " for c in plain).split())


def country_for_region(region: str) -> str:
    name = normalize(region)
    if name in {"luxembourg", "grand duche du luxembourg", "grand duche de luxembourg", "grand duchy of luxembourg"}:
        return "LU"
    if name in {"saarland", "rheinland pfalz", "rhineland palatinate", "rhenanie palatinat", "sarre"}:
        return "DE"
    if name in {"wallonie", "wallonia", "wallonische region", "walloon region"}:
        return "BE"
    if name in {"lorraine", "grand est"}:
        return "FR"
    raise ValueError(f"Unknown SIG-GR region: {region!r}")


class Geography:
    def __init__(self) -> None:
        path = download(CONFIG["boundaries"], CACHE / "communes.geojson",
                        max_bytes=35_000_000)
        data = json.loads(path.read_text())
        municipalities = []
        for feature in data["features"]:
            p = feature["properties"]
            country = country_for_region(p["region"])
            geo = shapely.make_valid(shape(feature["geometry"]))
            municipalities.append((country,p["code"],p["name"],geo))
        lux = shapely.union_all([g for country,_,_,g in municipalities if country=="LU"])
        # The four source cadastres need not share every vertex on a river boundary.
        # The 0.0007 degree tolerance is approximately 50–80 metres near Luxembourg.
        near_border = lux.buffer(0.0007)
        hubs = {c:{normalize(v) for v in names} for c,names in CONFIG["hubs"].items()}
        self.records = []
        self.geometries = []
        for country, code, name, geo in municipalities:
            if country == "LU":
                kind = "national"
            elif near_border.intersects(geo):
                kind = "border"
            elif normalize(name) in hubs.get(country,set()):
                kind = "hub"
            else:
                continue
            point = geo.representative_point()
            self.records.append({"id":country+":"+str(code),"name":name,"country":country,
                                 "kind":kind,"lon":round(point.x,5),"lat":round(point.y,5)})
            self.geometries.append(geo)
        self.index = STRtree(self.geometries)
        self.counts = dict(Counter(item["country"] for item in self.records))
        self.version = sha(path)
        self.lux = lux

    def assign(self, longitudes, latitudes) -> dict[int,int]:
        points = shapely.points(longitudes, latitudes)
        point_indexes, geo_indexes = self.index.query(points, predicate="intersects")
        matched = {}
        for point_index, geo_index in zip(point_indexes,geo_indexes):
            matched.setdefault(int(point_index),int(geo_index))
        return matched

    def map_payload(self) -> dict:
        features = []
        for record, geo in zip(self.records, self.geometries):
            features.append({"type":"Feature","properties":record,
                             "geometry":mapping(shapely.simplify(geo,0.001, preserve_topology=True))})
        return {"type":"FeatureCollection","features":features}
