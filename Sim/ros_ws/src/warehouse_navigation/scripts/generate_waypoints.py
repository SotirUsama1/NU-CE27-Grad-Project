#!/usr/bin/env python3
"""Builds config/waypoints.yaml: a named, checked place to drive to for everything in the semantic database.

The semantic database (maps/semantic.json, made by the mapping branch's generate_semantic_db.py from
Our_Structured_Warehouse.world) says where every rack, zone, the dock, the truck and every labelled box is.
A robot cannot drive to the middle of a rack, so for each of them this picks the stand-off point:
  * on floor the robot can reach from the home position (a route exists that respects the 0.625 m the
    planner keeps from obstacles),
  * with room all round (0.95 m from any obstacle if possible, else 0.85 m, else 0.75 m),
  * as close to the thing as that allows,
  * facing it.
Plus FIXED_PLACES below (home, each robot's start pose, packing station, receiving dock): plain floor
points with no model, written as given.
Also config/racks.yaml (every rack: pose, size, shelf heights, posts; from the rack models in Sim/models) and, for
every box standing on a rack shelf, a place shelf_box_<label>: in the aisle in front of the box, facing away
from the rack (the arms are on the robots' rear), far enough from the rack face to turn on the spot
(warehouse_nav/racks.py APPROACH_FROM_FACE); with the rack, level and face it belongs to.
Run (needs numpy and pyyaml, so inside the container):
  python3 scripts/generate_waypoints.py
"""
import math
import os
import sys

import numpy as np
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, PKG)
from warehouse_nav.grid import GridMap, reachable_from  # noqa: E402
from warehouse_nav.racks import APPROACH_FROM_FACE, Racks, from_rack, rack_geometry  # noqa: E402

MODELS = os.path.normpath(os.path.join(PKG, '..', '..', '..', 'models'))   # Sim/models (in the container /main/models)
WORLD = os.path.normpath(os.path.join(PKG, '..', '..', '..', 'worlds', 'Our_Structured_Warehouse',
                                      'Our_Structured_Warehouse.world'))       # box masses

HOME = (-1.5, 2.0, 0.0)          # an open spot near the start; everything must be reachable from it
PASS_CLEARANCE = 0.625           # the planner's keep-out: half width 0.345 + footprint padding 0.28
CLEARANCES = (0.95, 0.85, 0.75)  # wanted room around a place, best first
GOAL_CLEARANCE = 0.75            # room the navigator wants around any goal (warehouse_nav navigator.py)
# Easy shelf boxes (config/shelf_easy_boxes.yaml; warehouse_gripper pick.py takes them off the shelf): the level
# each arm reaches, the weight it carries, and aisle room in front: at least 2.5 m (in the 2 m aisles a robot
# pulling a box out ends with its front at the racks across, and could not turn to leave without rubbing them)
MAX_WIDTH = 0.6                  # m along the shelf (pick.py SHELF_MAX_WIDTH: the arm pushes wider boxes)
EASY = {'huskies_level_2': {'level': 2, 'max_kg': 4.0, 'aisle': 2.5},
        'jackal_level_1': {'level': 1, 'max_kg': 2.0, 'aisle': 2.5}}
MAX_DISTANCE = 3.0               # how far from the thing the stand-off point may be

# Places that are not models in the world: plain floor points, used as given (x, y, yaw, kind, description).
# The home_<robot> places are the start poses the test commands spawn the robots at.
FIXED_PLACES = {
    'home': (*HOME, 'home', 'open floor near the start'),
    'home_husky1': (-1.5, 2.0, 0.0, 'home', 'start pose of husky1'),
    'home_mir1': (-1.5, 4.0, 0.0, 'home', 'start pose of mir1'),
    'home_mir2': (6.0, 24.5, 0.0, 'home', 'start pose of mir2'),
    'home_jackal1': (4.0, 7.5, 0.0, 'home', 'start pose of jackal1'),
    'packing_station_1': (9.0, 10.5, 0.0, 'station', 'packing station 1 (floor point, no model)'),
    # heading: the way robots arrive (from the dock entrance at about (-0.84, 20.25)), so they need not turn
    # on the spot next to the dock walls (with 1.57, north, husky2 stalled 0.4 m short turning)
    'receiving_dock': (-3.74, 24.355, 2.19, 'dock', 'receiving dock (floor point, no model)'),
    # Where the Jackal sets down the small boxes it carries hanging behind it: near its start (under 6 m, the
    # longest trip it may make while carrying, warehouse_nav navigator.py MAX_CARRY_BEHIND_M), with 1.3 m of
    # room, away from the Huskies' start places and routes
    'jackal_drop_1': (-6.04, -0.30, 0.0, 'drop', 'Jackal drop place, south of its start'),
    'jackal_drop_2': (-4.84, 8.95, 0.0, 'drop', 'Jackal drop place, north of its start'),
    # Peter's conveyor demo (runFleetConveyorDemo.sh): a robot backs up to the belt (rear facing it) and
    # pick.py --place --on-conveyor puts the box on the moving belt; then it waits in a lineup slot.
    # The sixth value is distance_to_target: how far the belt is from the place.
    'conveyor_west': (-2.85, 27.2, 3.14, 'dock', 'west side of shipping dock conveyor (rear facing belt)', 0.95),
    'conveyor_east': (0.2, 27.8, 0.0, 'dock', 'east side of shipping dock conveyor (rear facing belt)', 0.95),
    'conveyor_south': (-1.34, 24.25, -1.57, 'dock', 'south end of shipping dock conveyor (rear facing belt)', 0.9),
    'conveyor_lineup_1': (1.6, 24.4, 3.14, 'dock', 'post-delivery lineup slot 1 next to shipping dock conveyor'),
    'conveyor_lineup_2': (1.6, 26.0, 3.14, 'dock', 'post-delivery lineup slot 2 next to shipping dock conveyor'),
    'conveyor_lineup_3': (1.6, 27.5, 3.14, 'dock', 'post-delivery lineup slot 3 next to shipping dock conveyor'),
}


def norm(name):
    return str(name).strip().lower().replace(' ', '_').replace('-', '_')


def distance_to_rect(px, py, cx, cy, yaw, w, l):
    """Distance from points to a rectangle (centre, yaw, size w along its x and l along its y)."""
    dx, dy = px - cx, py - cy
    lx = math.cos(-yaw) * dx - math.sin(-yaw) * dy
    ly = math.sin(-yaw) * dx + math.cos(-yaw) * dy
    return np.hypot(np.maximum(np.abs(lx) - w / 2, 0), np.maximum(np.abs(ly) - l / 2, 0))


def main():
    db = yaml.safe_load(open(os.path.join(PKG, 'maps', 'semantic.json')))
    gm = GridMap.from_yaml(os.path.join(PKG, 'maps', 'warehouse.yaml'))
    reach = reachable_from(~np.zeros_like(gm.occupied) & gm.clear_of_obstacles(PASS_CLEARANCE), gm.cell(*HOME[:2]))
    ok = {c: reach & gm.clear_of_obstacles(c) for c in CLEARANCES}
    rows_cols = {c: np.nonzero(ok[c]) for c in CLEARANCES}
    xy = {c: gm.xy(*rows_cols[c]) for c in CLEARANCES}

    entries = {}
    skipped = []

    def add(name, kind, cx, cy, yaw, w, l, rect=True, info=''):
        for c in CLEARANCES:
            xs, ys = xy[c]
            d = distance_to_rect(xs, ys, cx, cy, yaw, w, l) if rect else np.hypot(xs - cx, ys - cy)
            near = np.nonzero(d <= MAX_DISTANCE)[0]
            if len(near) == 0:
                continue
            k = near[np.argmin(d[near])]
            entries[norm(name)] = {
                'x': round(float(xs[k]), 2), 'y': round(float(ys[k]), 2),
                'yaw': round(math.atan2(cy - ys[k], cx - xs[k]), 2),
                'kind': kind, 'clearance': c, 'distance_to_target': round(float(d[k]), 2),
                'description': info or name}
            return
        skipped.append(name)

    for name, e in db.items():
        t, p = e.get('model_type', ''), e['position']
        dim = e.get('physical_dimensions', {})
        w, l, yaw = dim.get('width_x', 0.5), dim.get('length_y', 0.5), e.get('rotation_yaw', 0.0)
        if t.startswith('warehouse_rack'):
            add(name, 'rack', p['x'], p['y'], yaw, w, l, info=f'rack {name.split("_", 1)[1]}')
        elif t == 'labeled_box':
            add('box_' + e['label'], 'box', p['x'], p['y'], 0, 0, 0, rect=False, info=f'box {e["label"]}')
        elif t == 'dock_conveyor':
            add('dock', 'dock', p['x'], p['y'], yaw, w, l, info='shipping dock conveyor')
        elif t == 'delivery_truck':
            add('truck', 'dock', p['x'], p['y'], yaw, w, l, info='delivery truck')
        elif name.startswith('zone_') and name.endswith('_layout'):
            z = name.split('_')[1]
            add(f'zone_{z}', 'zone', p['x'], p['y'], 0, 0, 0, rect=False, info=f'centre of zone {z}')

    # Racks (config/racks.yaml) and a shelf_ place for every box on a rack shelf
    racks = {}
    for name, e in db.items():
        t = e.get('model_type', '')
        if t.startswith('warehouse_rack'):
            g = rack_geometry(os.path.join(MODELS, t, 'model.sdf'))
            racks[norm(name)] = {'model': t, 'x': e['position']['x'], 'y': e['position']['y'],
                                 'yaw': e.get('rotation_yaw', 0.0), **g}
    with open(os.path.join(PKG, 'config', 'racks.yaml'), 'w') as f:
        f.write('# Generated by scripts/generate_waypoints.py from maps/semantic.json and the rack models; do not edit\n'
                '# by hand. Rack frame: x across its depth, y along its length (warehouse_nav/racks.py).\n')
        yaml.safe_dump({'racks': racks}, f, sort_keys=False, default_flow_style=None)
    rk = Racks(racks=racks)
    roomy = reach & gm.clear_of_obstacles(GOAL_CLEARANCE)     # what the navigator accepts as a goal

    def aisle(where):
        """free floor in front of the box, from the rack face straight out (m; least of three lines across it)"""
        r = racks[where['rack']]
        free = []
        for dy in (-0.3, 0.0, 0.3):
            d = 0.05
            while d < 6.0:
                x, y = from_rack(r, where['face'] + where['side'] * d, where['y_in_rack'] + dy)
                rr, cc = gm.cell(x, y)
                if not (0 <= rr < gm.occupied.shape[0] and 0 <= cc < gm.occupied.shape[1]) or gm.occupied[rr, cc]:
                    break
                d += gm.res
            free.append(d)
        return round(min(free), 2)
    import re
    world = open(WORLD).read()
    mass = {m.group(1): float(m.group(2))
            for m in re.finditer(r"<model name='(box_[^']+)'>.*?<mass>([\d.]+)</mass>", world, re.S)}
    easy = {k: [] for k in EASY}
    shelf_levels, no_spot = {}, []
    for name, e in db.items():
        if e.get('model_type') != 'labeled_box':
            continue
        p, el = e['position'], e.get('elevation', {})
        where = rk.shelf_of(p['x'], p['y'], el.get('shelf_bottom_z', p['z'] - e['physical_dimensions']['height_z'] / 2))
        if where is None:
            continue
        free = aisle(where)
        # the middle of the aisle first (room to turn and to make the last corrections), else nearest first
        middle = round(min(max(free / 2, APPROACH_FROM_FACE[0]), APPROACH_FROM_FACE[-1]), 2)
        for dist in (middle,) + APPROACH_FROM_FACE:
            x, y, yaw = rk.approach(where, dist)
            r, c = gm.cell(x, y)
            if 0 <= r < roomy.shape[0] and 0 <= c < roomy.shape[1] and roomy[r, c]:
                place = norm('shelf_box_' + e['label'])
                entries[place] = {
                    'x': round(x, 2), 'y': round(y, 2), 'yaw': round(yaw, 2), 'kind': 'shelf',
                    'clearance': GOAL_CLEARANCE, 'distance_to_target': dist,
                    'description': f'in front of box {e["label"]} ({where["rack"]}, level {where["level"]})',
                    'rack': where['rack'], 'level': where['level'], 'side': where['side'], 'aisle': free}
                shelf_levels[where['level']] = shelf_levels.get(where['level'], 0) + 1
                model = 'box_' + e['label'].replace('-', '_')
                d = e['physical_dimensions']
                for k, rule in EASY.items():
                    if (where['level'] == rule['level'] and mass.get(model, 99) <= rule['max_kg']
                            and free >= rule['aisle'] and d['length_y'] <= MAX_WIDTH):
                        easy[k].append({'box': model, 'place': place, 'rack': where['rack'], 'mass_kg': mass[model],
                                        'size_m': [d['width_x'], d['length_y'], d['height_z']], 'aisle_m': free})
                break
        else:
            no_spot.append(e['label'])
    easy_path = os.path.join(PKG, 'config', 'shelf_easy_boxes.yaml')
    # Peter keeps this list by hand since dd6b88b (it matches the dynamic boxes of his world): rewrite it only while
    # it is still this script's own output
    hand_made = os.path.exists(easy_path) and not open(easy_path).readline().startswith('# Generated by')
    if hand_made:
        print('config/shelf_easy_boxes.yaml is kept as it is (edited by hand)')
    with open(os.devnull if hand_made else easy_path, 'w') as f:
        f.write('# Generated by scripts/generate_waypoints.py; do not edit by hand.\n'
                '# Boxes on rack shelves the robots pick (front-face grip, pulled straight out; warehouse_gripper pick.py).\n'
                '# husky1 (UR10e) and husky2 (UR5e): level 2, boxes up to 4 kg, 0.6 m wide.  jackal1 (UR3e): level 1, 2 kg boxes.\n'
                '# Only boxes with room in the aisle to pull them out. place: where the robot drives first\n'
                '# (config/waypoints.yaml), then: pick.py <box> --robot <robot>\n')
        yaml.safe_dump({k: sorted(v, key=lambda b: b['box']) for k, v in easy.items()}, f, sort_keys=False,
                       default_flow_style=None, width=200)
    print(('kept by hand; this script found ' if hand_made else 'easy shelf boxes: ') + ', '.join(f'{k} {len(v)}' for k, v in easy.items()))
    print(f'{len(racks)} racks written to config/racks.yaml; shelf places per level: {dict(sorted(shelf_levels.items()))}; '
          f'{len(no_spot)} boxes on shelves with no place in front: {no_spot[:10]}')

    # Fixed places: written as given; clearance is the measured distance to the nearest obstacle.
    # A warning if a Husky could not get there from home (too close to obstacles or walled off).
    obstacle_xs, obstacle_ys = gm.xy(*np.nonzero(gm.occupied))
    for name, (x, y, yaw, kind, info, *target) in FIXED_PLACES.items():
        room = float(np.min(np.hypot(obstacle_xs - x, obstacle_ys - y)))
        entries[name] = {'x': x, 'y': y, 'yaw': yaw, 'kind': kind, 'clearance': math.floor(room * 100) / 100,
                         'distance_to_target': target[0] if target else 0.0, 'description': info}
        if not reach[gm.cell(x, y)]:
            print(f'WARNING: {name} ({x}, {y}) is not reachable for a Husky from home '
                  f'({room:.2f} m from the nearest obstacle)')
    out = os.path.join(PKG, 'config', 'waypoints.yaml')
    with open(out, 'w') as f:
        f.write('# Generated by scripts/generate_waypoints.py from maps/semantic.json; do not edit by hand.\n'
                '# Names are lower case; "A-001" style box labels become box_a_001.\n')
        yaml.safe_dump({'places': dict(sorted(entries.items()))}, f, sort_keys=False, default_flow_style=None)
    kinds = {}
    for v in entries.values():
        kinds[v['kind']] = kinds.get(v['kind'], 0) + 1
    print(f'{len(entries)} places written to {out}: {kinds}')
    low = [n for n, v in entries.items() if v['clearance'] and v['clearance'] < 0.95 and v['kind'] != 'shelf']
    print(f'{len(low)} of them have less than 0.95 m of room; {len(skipped)} have no reachable stand-off point: {skipped[:10]}')


if __name__ == '__main__':
    main()
