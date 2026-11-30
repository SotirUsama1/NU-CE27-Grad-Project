#!/usr/bin/env python3
"""Build llm_planner/config/boxes.json (the items the planner knows) from the files on devvv.

Sources:
  Sim/worlds/Our_Structured_Warehouse/Our_Structured_Warehouse.world      boxes and racks
  Sim/ros_ws/src/warehouse_navigation/config/waypoints.yaml               the team's named places
Names follow waypoints.yaml (lower case): world box "box_A_001" -> item "box_a_001", and its
pick place is the place with the same name (the approach pose go_to.py drives to).

Also checks llm_planner/config/extra_places.json against the Nav2 planning map.

Run from the repo root:  python3 llm_planner/tools/build_boxes.py
"""
import json
import math
import os
import sys

import numpy as np
import yaml
from PIL import Image
from scipy import ndimage

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
NAV = os.path.join(ROOT, 'Sim', 'ros_ws', 'src', 'warehouse_navigation')
WORLD = os.path.join(ROOT, 'Sim', 'worlds', 'Our_Structured_Warehouse', 'Our_Structured_Warehouse.world')
CONFIG = os.path.join(ROOT, 'llm_planner', 'config')

sys.path.insert(0, os.path.join(NAV, 'scripts'))
import generate_map as gm  # noqa: E402  (same world parsing that built the Nav2 map)

# Shelf heights of the rack models (bottom of each level, m). 5-level racks in zones A, B; 4-level in C, D.
LEVELS = {5: [0.102, 0.552, 1.002, 1.452, 1.902], 4: [0.102, 0.682, 1.262, 1.842]}
MIN_CLEARANCE = 0.6   # m, for the extra places; Husky half-width is 0.345 m


def clearance_fn():
    meta = yaml.safe_load(open(os.path.join(NAV, 'maps', 'warehouse.yaml')))
    img = np.array(Image.open(os.path.join(NAV, 'maps', meta['image'])))
    dist = ndimage.distance_transform_edt(img > 250) * meta['resolution']
    ox, oy, res, h = meta['origin'][0], meta['origin'][1], meta['resolution'], img.shape[0]
    return lambda x, y: float(dist[h - 1 - int((y - oy) / res), int((x - ox) / res)])


def main():
    places = yaml.safe_load(open(os.path.join(NAV, 'config', 'waypoints.yaml')))['places']
    models = gm.read_world(WORLD)

    racks = {}
    for m in models:
        if m['name'].startswith('rack_'):
            r = gm.solid_rack(m, gm.collision_boxes(m))
            r['levels'] = 5 if '5lvl' in m['type'] else 4
            racks[m['name'].lower()] = r

    boxes = {}
    for m in models:
        if not m['name'].startswith('box_'):
            continue
        name = m['name'].lower()
        el = m['element']
        size = [float(v) for v in el.find('.//collision/geometry/box/size').text.split()]
        mass = float(el.find('link').findtext('inertial/mass'))
        bottom = m['z'] - size[2] / 2
        home = None
        for rname, r in racks.items():
            c, s = math.cos(-r['yaw']), math.sin(-r['yaw'])
            lx = c * (m['x'] - r['x']) - s * (m['y'] - r['y'])
            ly = s * (m['x'] - r['x']) + c * (m['y'] - r['y'])
            if abs(lx) <= r['sx'] / 2 + 0.05 and abs(ly) <= r['sy'] / 2 + 0.05:
                home = rname
                break
        level = None
        if home:
            heights = LEVELS[racks[home]['levels']]
            level = min(range(len(heights)), key=lambda i: abs(heights[i] - bottom)) + 1
        boxes[name] = {'mass_kg': mass, 'size_m': size, 'rack': home, 'level': level,
                       'z_bottom_m': round(bottom, 3),
                       'pick_location': name if name in places else None}

    json.dump(boxes, open(os.path.join(CONFIG, 'boxes.json'), 'w'), indent=1)
    on_racks = sum(1 for b in boxes.values() if b['rack'])
    no_place = [n for n, b in boxes.items() if not b['pick_location']]
    print(f'{len(boxes)} boxes ({on_racks} on racks); without a named place: {len(no_place)}')

    clearance = clearance_fn()
    extra = json.load(open(os.path.join(CONFIG, 'extra_places.json')))
    for name, p in extra['places'].items():
        c = clearance(p['x'], p['y'])
        flag = '' if c >= MIN_CLEARANCE else '   <-- TOO TIGHT'
        clash = '   <-- NAME ALSO IN waypoints.yaml' if name in places else ''
        print(f'extra place {name}: clearance {c:.2f} m{flag}{clash}')


if __name__ == '__main__':
    main()
