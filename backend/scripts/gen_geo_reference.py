"""Regenerate frontend/src/utils/geoReference.json from the pycountry (ISO 3166-1/-2) and tzdata packages.

Run:  python -m scripts.gen_geo_reference
Subdivisions are stored as the ISO 3166-2 suffix (IN-TS -> "TS"), which is what seller_legal_entities.subdivision_code holds.
Nothing is typed in by hand: every code and name below comes from the two packages."""
import json
from importlib import resources
from pathlib import Path

import pycountry

OUT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "geoReference.json"


def build() -> dict:
    countries = sorted(([c.alpha_2, getattr(c, "common_name", None) or c.name] for c in pycountry.countries), key=lambda x: x[1])
    subs: dict = {}
    for s in pycountry.subdivisions:
        cc, _, suffix = s.code.partition("-")
        subs.setdefault(cc, []).append([suffix, s.name])
    for v in subs.values():
        v.sort(key=lambda x: x[1])
    tz: dict = {}
    zone_tab = resources.files("tzdata.zoneinfo").joinpath("zone.tab").read_text(encoding="utf-8")
    for line in zone_tab.splitlines():
        if line and not line.startswith("#"):
            cc, _coords, zone, *_ = line.split("\t")
            tz.setdefault(cc, []).append(zone)
    import zoneinfo
    return {"countries": countries, "subdivisions": subs, "timezones": tz, "allTimezones": sorted(zoneinfo.available_timezones())}


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("wrote", OUT, OUT.stat().st_size, "bytes")
