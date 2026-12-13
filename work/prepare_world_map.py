"""Prepare the compact world layer for the start map from Natural Earth.

Run by hand when the source changes; the build reads only the prepared file:

    python work/prepare_world_map.py ne_10m_admin_0_countries_rus.geojson

Source: Natural Earth 1:10m Admin 0 – Countries, Russian point of view
(https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_10m_admin_0_countries_rus.geojson),
the same family as natural-earth-admin1.geojson. Public domain.

Russia keeps only a coarse outline here: it is drawn at world scale, where
region borders fade out; up close the region file draws Russia. Antarctica is
skipped (no starts, and it takes a third of a Mercator world). Countries
bordering Russia keep more detail so that their shared border does not leave
gaps next to the region outlines when the map is zoomed in.
"""
import hashlib
import json
import math
import sys
from pathlib import Path

OUTPUT = Path(__file__).with_name('natural-earth-countries.json')
SKIP = {'ATA'}
NEIGHBOURS = {'NOR', 'FIN', 'EST', 'LVA', 'LTU', 'POL', 'BLR', 'UKR', 'GEO', 'AZE', 'KAZ', 'CHN', 'MNG', 'PRK',
              'ABK', 'SOS'}
TOLERANCE = {True: 0.004, False: 0.02}       # degrees
MIN_AREA = {True: 0.0004, False: 0.004}      # square degrees: drops rocks, keeps small island states


def simplify(points, eps):
    if len(points) <= 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = points[a], points[b]
        dx, dy = bx - ax, by - ay
        den = dx * dx + dy * dy
        best, index = -1.0, None
        for i in range(a + 1, b):
            px, py = points[i]
            if den:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / den))
                distance = math.hypot(px - ax - t * dx, py - ay - t * dy)
            else:
                distance = math.hypot(px - ax, py - ay)
            if distance > best:
                best, index = distance, i
        if index is not None and best > eps:
            keep[index] = True
            stack += [(a, index), (index, b)]
    return [p for p, kept in zip(points, keep) if kept]


def area(ring):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]))) / 2


def main(source):
    raw = Path(source).read_bytes()
    features = json.loads(raw)['features']
    countries = []
    for feature in features:
        props, geometry = feature['properties'], feature['geometry']
        code = props['ADM0_A3'] or props['ADM0_A3_RU']
        if code in SKIP or not geometry:
            continue
        near = code in NEIGHBOURS
        polygons = [geometry['coordinates']] if geometry['type'] == 'Polygon' else geometry['coordinates']
        rings = []
        for polygon in polygons:
            for ring in polygon:
                points = simplify([(float(x), float(y)) for x, y in ring], TOLERANCE[near])
                if len(points) >= 4 and area(points) >= MIN_AREA[near]:
                    rings.append([[round(x, 3), round(y, 3)] for x, y in points[:-1]])
        if rings:
            countries.append(dict(code=code, near=near, iso2=props.get('ISO_A2_EH'), name=props.get('NAME_RU') or props.get('NAME') or '',
                                  rings=rings))
    countries.sort(key=lambda country: country['code'])
    data = dict(source='Natural Earth 1:10m Admin 0 Countries, Russian point of view',
                source_sha256=hashlib.sha256(raw).hexdigest(), countries=countries)
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    print(OUTPUT, len(countries), 'countries', sum(len(r) for c in countries for r in c['rings']), 'points',
          OUTPUT.stat().st_size, 'bytes')


if __name__ == '__main__':
    main(sys.argv[1])
