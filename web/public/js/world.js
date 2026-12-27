// The warehouse as the project's own files describe it (data/world.json): lookups the rest of the site shares.

const ORDER = ['husky1', 'mir1', 'jackal1'];

export async function loadWorld(url = 'data/world.json') {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not load the warehouse map (${response.status}).`);
  return makeWorld(await response.json());
}

export function makeWorld(data) {
  const { boxes, places, robots, racks } = data;
  const names = { dock: 'the dock', staging: 'staging', home: 'home' };

  const world = {
    ...data,
    robotIds: ORDER,
    isBox: id => id in boxes,
    label: id => boxes[id]?.label ?? id,
    // robots that can take the box off its shelf, the same limits the backend checks
    carriers(id) {
      const box = boxes[id];
      if (!box || box.fixed || !box.stand) return [];
      return ORDER.filter(name => {
        const r = robots[name];
        return box.kg <= r.kg && r.levels.includes(box.level) && box.w <= r.maxW && box.d <= r.maxD;
      });
    },
    whyNot(id) {
      const box = boxes[id];
      if (!box) return `there is no box ${id} in the catalog`;
      if (box.fixed) return `${box.label} is fixed in place`;
      if (!box.stand) return `no robot can stand in front of ${box.label}`;
      return `no robot can reach or lift ${box.label}`;
    },
    // "slot:box_x" or a box id is that box's own shelf spot
    placeName(node) {
      if (!node) return '';
      const id = node.replace(/^slot:/, '');
      if (boxes[id]) return `${boxes[id].label}’s spot`;
      if (/^zone_[a-d]$/.test(id)) return `zone ${id.slice(-1).toUpperCase()}`;
      if (names[id]) return names[id];
      if (id.startsWith('wait_')) return 'a waiting spot';
      if (id.startsWith('rack_')) return id.replace(/^rack_(\w+)_(\d)$/, (_, a, b) => `rack ${a.toUpperCase()}-${b}`);
      return places[id]?.label ?? id;
    },
    rackName: id => id.replace(/^rack_(\w+)_(\d)$/, (_, a, b) => `rack ${a.toUpperCase()}-${b}`),
    // where a robot stands for a node: [x, y, yaw]
    stand(node) {
      const id = node.replace(/^slot:/, '');
      const box = boxes[id];
      if (box) return box.stand ?? [box.node[0], box.node[1], Math.atan2(box.pos[1] - box.node[1], box.pos[0] - box.node[0])];
      const place = places[id];
      if (!place) return null;
      if (id === 'dock') return [-1.5, place.y + 0.35, Math.PI / 2];
      return [place.x, place.y, id === 'staging' ? 0 : Math.PI / 2];
    },
  };
  return world;
}

// where a box ends when a robot puts it down: on the shelf spot, on the belt, or on the floor in front of the robot,
// next to the n boxes already there
export function dropSpot(world, node, boxId, n = 0) {
  const id = node.replace(/^slot:/, ''), size = world.boxes[boxId]?.size ?? [0.4, 0.4, 0.3];
  const spot = world.boxes[id];
  if (spot) return [spot.pos[0], spot.pos[1], spot.pos[2] - spot.size[2] / 2 + size[2] / 2];
  if (id === 'dock') return [...BELT.start, 0.63 + size[2] / 2];
  const [x, y, yaw] = world.stand(id) ?? [0, 0, 0];
  const side = (n % 2 ? 1 : -1) * Math.ceil(n / 2) * 0.75, out = 1.1;
  return [x + Math.cos(yaw) * out - Math.sin(yaw) * side, y + Math.sin(yaw) * out + Math.cos(yaw) * side, size[2] / 2];
}

// the dock belt runs from the robots into the truck (Sim/models/dock_conveyor: 0.3 m/s)
export const BELT = { start: [-1.34, 25.44], end: 30.4, speed: 0.3 };
// the nth delivered box on the truck bed: [x, y, top of the bed]
export const truckSlot = n => [-1.34 + (n % 3 - 1) * 0.68, 34.8 - (Math.floor(n / 3) % 6) * 0.65, 0.6];
export const wrap = a => Math.atan2(Math.sin(a), Math.cos(a));
export const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
