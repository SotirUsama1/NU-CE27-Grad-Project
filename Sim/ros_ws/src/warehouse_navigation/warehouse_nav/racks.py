"""The warehouse racks: where they stand, their shelves and posts (config/racks.yaml, made by
scripts/generate_waypoints.py from maps/semantic.json and the rack models), and what that means for a box on a
shelf: which rack, level, face and bay it is on, and where a robot stands to work on it.

A rack, in its own frame (x across its depth, y along its length, z up, origin on the floor at its centre):
  * shelves: boards `board` m thick, their tops at `shelf_tops` (level 1 is the lowest, on the floor);
  * posts: square, `post_size` m, at x = +-(depth / 2 - post_size / 2) and y = each of `posts_y`;
  * two faces: x = +depth / 2 (side +1) and x = -depth / 2 (side -1). Boxes stand on both sides.
The robots' arms are on their rear, so a robot works on a shelf with its rear to the rack face.
"""
import math
import os

import yaml

APPROACH_FROM_FACE = (0.80, 0.90, 1.00, 1.10)   # m from the rack face to the robot's centre where it arrives, nearest
                                          # first: room to turn on the spot (a Husky's corners sweep 0.61 m)
                                          # and the navigator's 0.75 m of room around a goal


def default_path():
    try:
        from ament_index_python.packages import get_package_share_directory
        return os.path.join(get_package_share_directory('warehouse_navigation'), 'config', 'racks.yaml')
    except Exception:   # not built yet: use the source tree
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', 'racks.yaml')


def to_rack(rack, x, y):
    """World (x, y) in the rack's frame."""
    dx, dy = x - rack['x'], y - rack['y']
    c, s = math.cos(rack['yaw']), math.sin(rack['yaw'])
    return c * dx + s * dy, -s * dx + c * dy


def from_rack(rack, xl, yl):
    """The rack's frame (x, y) in the world."""
    c, s = math.cos(rack['yaw']), math.sin(rack['yaw'])
    return rack['x'] + c * xl - s * yl, rack['y'] + s * xl + c * yl


class Racks:
    def __init__(self, path=None, racks=None):
        self.racks = racks if racks is not None else yaml.safe_load(open(path or default_path()))['racks']

    def rack_at(self, x, y, margin=0.05):
        """The name of the rack whose outline (plus margin) holds the point (x, y), or None."""
        for name, r in self.racks.items():
            xl, yl = to_rack(r, x, y)
            if abs(xl) <= r['depth'] / 2 + margin and abs(yl) <= r['length'] / 2 + margin:
                return name
        return None

    def shelf_of(self, x, y, bottom_z):
        """Where a box whose bottom is at bottom_z, centred at (x, y), stands: a dict with rack, level (1 = the
        lowest), shelf_top, clear_above (m between this shelf's top and the underside of the next board; None
        for the top shelf), side (+1 or -1: the face it is nearer to), face (m: the face's x in the rack frame),
        bay (index between posts), bay_y (the bay's two post centres, rack frame), y_in_rack; or None if the
        point is not on a rack or not on a shelf (more than 3 cm above or below a shelf top)."""
        name = self.rack_at(x, y)
        if name is None:
            return None
        r = self.racks[name]
        tops = r['shelf_tops']
        level = min(range(len(tops)), key=lambda i: abs(tops[i] - bottom_z))
        if abs(tops[level] - bottom_z) > 0.03:
            return None
        xl, yl = to_rack(r, x, y)
        side = 1 if xl >= 0 else -1
        posts = r['posts_y']
        bay = max(0, min(len(posts) - 2, sum(1 for p in posts if p <= yl) - 1))
        above = tops[level + 1] - r['board'] - tops[level] if level + 1 < len(tops) else None
        return {'rack': name, 'level': level + 1, 'shelf_top': tops[level],
                'clear_above': None if above is None else round(above, 3), 'side': side,
                'face': side * r['depth'] / 2, 'bay': bay, 'bay_y': [posts[bay], posts[bay + 1]],
                'y_in_rack': yl}

    def outlines(self):
        """Every rack as a filled box in the world: {name: ((x, y, z) lowest corner, (x, y, z) highest corner)}. The
        racks stand along x or along y. Its top: a box's height above the highest shelf."""
        out = {}
        for name, r in self.racks.items():
            c, s = abs(math.cos(r['yaw'])), abs(math.sin(r['yaw']))
            hx, hy = (c * r['depth'] + s * r['length']) / 2, (s * r['depth'] + c * r['length']) / 2
            out[name] = ((r['x'] - hx, r['y'] - hy, 0.0), (r['x'] + hx, r['y'] + hy, r['shelf_tops'][-1] + 0.5))
        return out

    def approach(self, where, distance):
        """The pose (x, y, yaw) a robot drives to for a box on a shelf (`where` from shelf_of): in front of the
        box, `distance` m from the rack face, facing away from the rack (its rear, with the arm, to the box)."""
        r = self.racks[where['rack']]
        x, y = from_rack(r, where['face'] + where['side'] * distance, where['y_in_rack'])
        yaw = r['yaw'] + (0.0 if where['side'] > 0 else math.pi)
        return x, y, math.atan2(math.sin(yaw), math.cos(yaw))


def rack_geometry(model_sdf):
    """Shelf tops, board thickness, post positions and size, depth and length from a rack model's model.sdf
    (collisions shelf_<i> and post_<j>_<k>, as in Sim/models/warehouse_rack_*)."""
    import re
    s = open(model_sdf).read()
    shelves, posts = [], []
    for name, pose, size in re.findall(
            r'<collision name="([^"]+)">\s*<pose>([^<]+)</pose>\s*<geometry><box><size>([^<]+)</size>', s):
        p = [float(v) for v in pose.split()]
        z = [float(v) for v in size.split()]
        if name.startswith('shelf_'):
            shelves.append((p[2] + z[2] / 2, z[2], z[0], z[1]))
        elif name.startswith('post_'):
            posts.append((p[0], p[1], z[0]))
    shelves.sort()
    return {'shelf_tops': [round(t, 3) for t, *_ in shelves], 'board': shelves[0][1],
            'depth': shelves[0][2], 'length': shelves[0][3],
            'posts_y': sorted({round(y, 4) for _, y, _ in posts}), 'post_size': posts[0][2]}
