#!/usr/bin/env python3
"""Fit backend/data/topo_graph.json to the floor in Nav2's map (maps/warehouse.pgm). Run it after
generate_topo_graph.py, which places the aisle points from the racks alone and so put 37 of them inside walls, racks
and pallets (2026-12-23): Nav2 could not reach them, and ways round a blocked spot were refused.

  * The cross lines of zones B and D go to their real corridors (LINES), one beside the racks and one between the two
    racks of each row: the generator does not turn the size of these racks by their yaw. Zones A and C get the crossing it leaves out, between the
    two racks of each column (GAPS).
  * An aisle point or junction with less than ROOM of free floor around it moves to the nearest place that has it and
    that a robot can drive to. Names stay.
  * A line between two such points that runs through an obstacle is removed: blocked spots and ways round them take
    lines as straight.
  * Two points with free, straight floor between them (at most JOIN) get a line when the way over the map's other lines
    is more than DETOUR times as long: the real corridors, shortest first.
  * Boxes, docks and wait places stay where they are. One whose point moved, or lies behind an obstacle, gets its line
    to the nearest point it can be driven to in a straight line. For a box that counts from where a robot stands to
    pick it (waypoints.yaml shelf_<box>): 112 boxes hung on the aisle behind their rack. OUTER adds the points missing
    in the corridors outside the outer racks.

  python3 fit_topo_to_map.py [--check]      --check: only report, exit 1 if the file does not fit the map
"""
import heapq
import json
import math
import os
import re
import sys

import numpy as np
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
MAPS = os.path.join(HERE, '..', 'maps')
PLACES = os.path.join(HERE, '..', 'config', 'waypoints.yaml')
GRAPH = os.path.join(HERE, *['..'] * 5, 'backend', 'data', 'topo_graph.json')
ROOM = 0.6            # m from a point to the nearest obstacle (the middle of a 2 m aisle has 1.0)
DRIVE = 0.45          # m from a robot's centre to the nearest obstacle while driving (half a MiR or Husky, and some)
STEP = 0.1            # m, the grid used here
DETOUR = 1.5          # times the straight length: more than this over other lines, and two points get their own
JOIN = 12.0           # m, the longest line added
BOX_LINE = 1.2        # generate_topo_graph.py SPUR_COST_FACTOR
LINE_POINTS = ('aisle', 'junction')
LINES = {'cross_D_v5_': 7.56, 'junction_D_5_': 7.56, 'cross_B_v15_': 12.46, 'junction_B_15_': 12.46,   # x, racks + 1 m
         'cross_D_v-7_n160': 0.76, 'cross_D_v-7_n161': 0.76,                 # beside rack_d1_0, to the dock
         'cross_D_v-7_': -1.24, 'junction_D_-7_': -1.24, 'cross_B_v27_': 21.26, 'junction_B_27_': 21.26}  # the middle
OUTER = {'aisle_A_west': (-3.5, -5.0), 'aisle_B_south': (25.6, -3.4), 'aisle_B_north': (27.6, 10.9),
         'aisle_C_east': (23.5, 24.6), 'aisle_D_south': (-7.6, 9.3), 'aisle_D_north': (-5.5, 23.6),
         'aisle_A_north_west': (-3.0, 0.8), 'aisle_C_south_east': (22.5, 18.1)}      # the corners to the last two
GAPS = {'A': -1.15, 'C': 21.35}                        # y of the middle of the gap


class Floor:
    """How far each place is from the nearest obstacle of Nav2's map, and the driving distance between places."""

    def __init__(self, start):
        info = yaml.safe_load(open(os.path.join(MAPS, 'warehouse.yaml')))
        raw = open(os.path.join(MAPS, info['image']), 'rb').read()
        head = re.match(rb'P5\s+(?:#.*\s+)*(\d+)\s+(\d+)\s+(\d+)\s', raw)
        full = np.frombuffer(raw[head.end():], np.uint8).reshape(int(head[2]), int(head[1]))[::-1] < 100
        k = round(STEP / info['resolution'])
        full = full[:full.shape[0] // k * k, :full.shape[1] // k * k]
        taken = full.reshape(full.shape[0] // k, k, full.shape[1] // k, k).any(axis=(1, 3))
        self.x0, self.y0 = info['origin'][:2]
        far = np.where(taken, 0.0, 1e9)                       # squared distance in cells, along one axis at a time
        for axis in (0, 1):
            f = np.moveaxis(far, axis, 0)
            best = f.copy()
            for d in range(1, 31):
                best[d:] = np.minimum(best[d:], f[:-d] + d * d)
                best[:-d] = np.minimum(best[:-d], f[d:] + d * d)
            far = np.moveaxis(best, 0, axis)
        self.room = np.minimum(np.sqrt(far) * STEP, 3.0)
        self.reached = np.isfinite(self.spread(start))

    def cell(self, x, y):
        return (min(max(int((y - self.y0) / STEP), 0), self.room.shape[0] - 1) if hasattr(self, 'room') else 0,
                min(max(int((x - self.x0) / STEP), 0), self.room.shape[1] - 1))

    def at(self, x, y):
        return self.room[self.cell(x, y)]

    def spread(self, start):
        """driving distance from `start` to every place"""
        cost = np.full(self.room.shape, np.inf)
        cost[self.cell(*start)] = 0.0
        todo = [(0.0, self.cell(*start))]
        while todo:
            c, (j, i) = heapq.heappop(todo)
            if c > cost[j, i]:
                continue
            for dj, di in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                a, b = j + dj, i + di
                if 0 <= a < cost.shape[0] and 0 <= b < cost.shape[1] and self.room[a, b] >= DRIVE:
                    n = c + STEP * math.hypot(dj, di)
                    if n < cost[a, b] - 1e-9:
                        cost[a, b] = n
                        heapq.heappush(todo, (n, (a, b)))
        return cost

    def straight(self, a, b, room=DRIVE - STEP):
        """no obstacle on the straight line from a to b"""
        n = max(2, int(math.dist(a, b) / STEP) * 2)
        return all(self.at(a[0] + (b[0] - a[0]) * s, a[1] + (b[1] - a[1]) * s) >= room for s in np.linspace(0, 1, n))

    def nearest(self, x, y):
        """the nearest place with ROOM that a robot can drive to"""
        j, i = np.nonzero((self.room >= ROOM + STEP / 2) & self.reached)
        px, py = self.x0 + (i + 0.5) * STEP, self.y0 + (j + 0.5) * STEP
        k = int(np.argmin(np.hypot(px - x, py - y)))
        return round(float(px[k]), 3), round(float(py[k]), 3)


def fit(graph):
    nodes, moved, dropped, kept = graph['nodes'], {}, [], []
    floor = Floor((nodes['dock']['x'], nodes['dock']['y']))

    def xy(name):
        return nodes[name]['x'], nodes[name]['y']
    for zone, y in GAPS.items():
        for x in sorted({nodes[n]['x'] for n in nodes if n.startswith(f'spine_{zone}_') and nodes[n]['y'] > y}):
            nodes.setdefault(f'junction_{zone}_{round(x)}_{round(y)}',
                             {'x': x, 'y': y, 'capacity': 2, 'type': 'junction', 'zone': zone})
    for name, (x, y) in OUTER.items():
        nodes.setdefault(name, {'x': x, 'y': y, 'capacity': 1, 'type': 'aisle', 'zone': name[6]})
    points = sorted(n for n in nodes if nodes[n]['type'] in LINE_POINTS)
    places = yaml.safe_load(open(PLACES))['places']
    stand = {n: (p['x'], p['y']) for n in nodes if (p := places.get(f'shelf_{n}'))}   # boxes that can be picked
    for name in points:
        old = xy(name)
        new = next((LINES[line] for line in LINES if name.startswith(line)), old[0]), old[1]
        if floor.at(*new) < ROOM - STEP / 2 or not floor.reached[floor.cell(*new)]:
            new = floor.nearest(*new)
        if math.dist(old, new) > STEP:
            moved[name], (nodes[name]['x'], nodes[name]['y']) = (old, new), new
    for edge in graph['edges']:
        a, b = edge['from'], edge['to']
        ends = [n for n in (a, b) if nodes[n]['type'] in LINE_POINTS]
        if len(ends) == 2 and not floor.straight(xy(a), xy(b)):
            dropped.append((a, b, edge['weight']))
            continue
        if len(ends) == 2 and (a in moved or b in moved):
            edge['weight'] = max(round(math.dist(xy(a), xy(b)), 3), 0.05)
        if len(ends) == 1:
            place = a if ends[0] == b else b
            at, free = stand.get(place, xy(place)), nodes[place]['type'] == 'box' and place not in stand
            if ends[0] in moved or not free and not floor.straight(at, xy(ends[0])):
                near = sorted(points, key=lambda n: math.dist(at, xy(n)))
                new = next((n for n in near if free or floor.straight(at, xy(n))), ends[0])
                if new != ends[0] or new in moved:
                    edge.update({'from': place, 'to': new, 'key': 'lock:edge:' + '_'.join(sorted((place, new))),
                                 'weight': round(math.dist(at, xy(new)) * BOX_LINE, 3)})
        kept.append(edge)
    added = join(floor, {n: xy(n) for n in points}, kept)
    graph['edges'] = kept + added
    return moved, dropped, added


def join(floor, points, edges):
    """the lines missing between `points` (name: x, y), next to `edges`"""
    near = {n: {} for n in points}
    for e in edges:
        if e['from'] in near and e['to'] in near:
            near[e['from']][e['to']] = near[e['to']][e['from']] = e['weight']
    added, names = [], list(points)
    pairs = sorted((math.dist(points[a], points[b]), a, b) for i, a in enumerate(names) for b in names[i + 1:])
    for direct, a, b in pairs:
        if direct > JOIN:
            break
        if over(near, a, b, max(DETOUR * direct, 0.1)) or not floor.straight(points[a], points[b], DRIVE):
            continue
        near[a][b] = near[b][a] = weight = max(round(direct, 3), 0.05)
        added.append({'from': a, 'key': 'lock:edge:' + '_'.join(sorted((a, b))), 'single_lane': False, 'to': b, 'weight': weight})
    return added


def over(near, a, b, limit):
    """b is at most `limit` m from a over the lines in `near`"""
    best, todo = {a: 0.0}, [(0.0, a)]
    while todo:
        c, n = heapq.heappop(todo)
        if n == b:
            return True
        for m, w in near[n].items():
            if c + w <= limit and c + w < best.get(m, math.inf):
                best[m] = c + w
                heapq.heappush(todo, (c + w, m))
    return False


def parts(graph):
    """the groups of places joined by lines, largest first"""
    near = {n: set() for n in graph['nodes']}
    for e in graph['edges']:
        near[e['from']].add(e['to'])
        near[e['to']].add(e['from'])
    out, left = [], set(near)
    while left:
        group, todo = set(), [left.pop()]
        while todo:
            n = todo.pop()
            group.add(n)
            todo += near[n] - group
        left -= group
        out.append(group)
    return sorted(out, key=len, reverse=True)


def main():
    path = next((a for a in sys.argv[1:] if not a.startswith('-')), GRAPH)
    graph = json.load(open(path))
    before = len(parts(graph))
    moved, dropped, added = fit(graph)
    for name, (old, new) in moved.items():
        print(f'moved   {name} {old} -> {new} ({math.dist(old, new):.2f} m)')
    for a, b, length in dropped:
        print(f'removed {a} - {b} ({length} m)')
    for e in added:
        print(f"added   {e['from']} - {e['to']} ({e['weight']} m)")
    groups = parts(graph)
    print(f'{len(moved)} points moved, {len(dropped)} lines removed, {len(added)} added; '
          f'groups of joined places: {before} -> {len(groups)}')
    if '--check' in sys.argv:
        return 1 if moved or dropped or added else 0
    with open(path, 'w') as f:
        json.dump(graph, f, indent=2)      # as the file is written today
    return 0


if __name__ == '__main__':
    sys.exit(main())
