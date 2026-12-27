// The three robots: a body each, one arm model, and a face that shows how it is doing.
// Everything a robot shows at a moment is worked out from that moment, so the film can run in any direction.
import * as THREE from 'three';
import { clamp, wrap } from '../world.js';
import { drawn, mat as plain, slab } from './shapes.js';

export const COLORS = { light: { husky1: '#f47230', mir1: '#257de0', jackal1: '#00b894' }, dark: { husky1: '#e76624', mir1: '#338ced', jackal1: '#00a888' } };

const BODY = {
  husky: { length: 0.99, deck: 0.4, base: -0.33, seat: 0.02, face: [0.4, 0.42, 0.2, 0.34], arm: [0.66, 0.6], wheel: [0.165, 0.12, 0.26, 0.3] },
  mir: { length: 0.8, deck: 0.33, base: -0.27, seat: 0.05, face: [0.33, 0.35, 0.16, 0.34], arm: [0.66, 0.6], wheel: null },
  jackal: { length: 0.51, deck: 0.28, base: -0.14, seat: 0.08, face: [0.235, 0.25, 0.13, 0.26], arm: [0.52, 0.5], wheel: [0.1, 0.05, 0.13, 0.19] },
};

const ease = v => { const x = clamp(v, 0, 1); return x * x * (3 - 2 * x); };

// ---- faces: eyes on a dark screen

const EYES = {
  open: (g, x) => { g.beginPath(); g.roundRect(x - 13, 34, 26, 44, 13); g.fill(); },
  blink: (g, x) => { g.beginPath(); g.roundRect(x - 15, 54, 30, 8, 4); g.fill(); },
  happy: (g, x) => { g.lineWidth = 11; g.beginPath(); g.arc(x, 70, 17, Math.PI * 1.08, Math.PI * 1.92); g.stroke(); },
  side: (g, x) => { g.beginPath(); g.roundRect(x - 1, 38, 24, 38, 12); g.fill(); },
  worry: (g, x, k) => { g.beginPath(); g.arc(x, 62, 15, 0, 7); g.fill(); g.lineWidth = 8; g.beginPath(); g.moveTo(x - 19, 35 + k * 5); g.lineTo(x + 19, 35 - k * 5); g.stroke(); },
  off: (g, x) => { g.lineWidth = 9; for (const d of [-1, 1]) { g.beginPath(); g.moveTo(x - 13, 58 - 13 * d); g.lineTo(x + 13, 58 + 13 * d); g.stroke(); } },
  look: (g, x) => { g.beginPath(); g.roundRect(x - 17, 42, 34, 28, 10); g.fill(); },
};
const LOOKS = { idle: 'open', drive: 'open', work: 'look', wait: 'side', ask: 'worry', stuck: 'worry', off: 'off', happy: 'happy' };
let faces = null;
const makeFaces = () => Object.fromEntries(Object.entries(EYES).map(([name, eye]) => [name, drawn(192, 112, (g, w, h) => {
  g.fillStyle = '#15181b'; g.beginPath(); g.roundRect(0, 0, w, h, 26); g.fill();
  g.fillStyle = g.strokeStyle = name === 'off' ? '#8b949b' : '#f4fbff'; g.lineCap = 'round';
  eye(g, 60, -1); eye(g, 132, 1);
})]));

// ---- one robot

export class Robot {
  constructor(id, type, mat = plain) {
    faces ??= makeFaces();
    this.id = id;
    this.spec = BODY[type];
    this.group = new THREE.Group();
    this.skin = mat('#fff'); this.dark = mat('#2c3136'); this.white = mat('#eef0ef'); this.trim = mat('#9aa2a8');
    this.lamp = new THREE.MeshBasicMaterial();
    this.wheels = [];
    this[type]();
    this.faceMat = new THREE.MeshBasicMaterial({ map: faces.open, transparent: true });
    const [fx, fz, fh, fw] = this.spec.face;
    this.face = new THREE.Mesh(new THREE.PlaneGeometry(fw, fh), this.faceMat);
    // tipped back, so it is seen from above as well as from the front; its top points to the back of the robot
    const tilt = new THREE.Group();
    tilt.position.set(fx, 0, fz + 0.035);
    tilt.rotation.y = 0.5;
    this.face.rotation.z = Math.PI / 2;
    tilt.add(this.face);
    const back = new THREE.Mesh(slab(fh + 0.05, fw + 0.05, 0.05, 0.05, 0.012), this.dark);
    back.position.z = -0.055;
    tilt.add(back);
    this.group.add(tilt);
    this.arm();
    this.group.traverse(o => { if (o.isMesh) o.castShadow = o !== this.face; });
  }

  part(geometry, material, x = 0, y = 0, z = 0) {
    const m = new THREE.Mesh(geometry, material);
    m.position.set(x, y, z);
    this.group.add(m);
    return m;
  }

  roll() {
    const [r, w, dx, dy] = this.spec.wheel;
    const tyre = new THREE.CylinderGeometry(r, r, w, 18), hub = new THREE.BoxGeometry(r * 1.1, w * 1.04, r * 0.28);
    for (const x of [-dx, dx]) for (const y of [-dy, dy]) {
      const wheel = new THREE.Group();
      wheel.add(new THREE.Mesh(tyre, this.dark), new THREE.Mesh(hub, this.trim));
      wheel.position.set(x, y, r);
      this.wheels.push(wheel);
      this.group.add(wheel);
    }
  }

  husky() {
    this.roll();
    this.part(slab(0.84, 0.44, 0.24, 0.06), this.dark, 0, 0, 0.1);
    this.part(slab(0.99, 0.6, 0.07, 0.1), this.skin, 0, 0, 0.33);
    this.part(slab(0.06, 0.5, 0.08, 0.03), this.trim, 0.47, 0, 0.2);
    this.part(slab(0.06, 0.5, 0.08, 0.03), this.trim, -0.47, 0, 0.2);
    this.part(slab(0.9, 0.03, 0.02, 0.01, 0), this.lamp, 0, 0.285, 0.395);
    this.part(slab(0.9, 0.03, 0.02, 0.01, 0), this.lamp, 0, -0.285, 0.395);
  }

  mir() {
    this.part(slab(0.74, 0.52, 0.06, 0.1), this.dark, 0, 0, 0.03);
    this.part(slab(0.8, 0.58, 0.13, 0.12), this.white, 0, 0, 0.08);
    this.part(slab(0.81, 0.59, 0.035, 0.12, 0.005), this.lamp, 0, 0, 0.205);
    this.part(slab(0.8, 0.58, 0.095, 0.12), this.skin, 0, 0, 0.235);
  }

  jackal() {
    this.roll();
    this.part(slab(0.42, 0.3, 0.14, 0.05), this.dark, 0, 0, 0.08);
    this.part(slab(0.51, 0.34, 0.07, 0.08), this.skin, 0, 0, 0.21);
    this.part(slab(0.4, 0.025, 0.015, 0.01, 0), this.lamp, 0, 0.155, 0.278);
    this.part(slab(0.4, 0.025, 0.015, 0.01, 0), this.lamp, 0, -0.155, 0.278);
  }

  arm() {
    const k = this.spec.arm[0] / 0.66, r = 0.052 * k;
    this.turn = new THREE.Group();
    this.turn.position.set(this.spec.base, 0, this.spec.deck);
    const base = new THREE.Mesh(new THREE.CylinderGeometry(0.095 * k, 0.11 * k, 0.12 * k, 20).rotateX(Math.PI / 2), this.white);
    base.position.z = 0.06 * k;
    const ring = new THREE.Mesh(new THREE.CylinderGeometry(0.098 * k, 0.098 * k, 0.03, 20).rotateX(Math.PI / 2), this.skin);
    ring.position.z = 0.13 * k;
    const link = () => new THREE.Mesh(new THREE.CylinderGeometry(r, r, 1, 14).rotateZ(Math.PI / 2), this.white);
    const joint = s => new THREE.Mesh(new THREE.CylinderGeometry(r * s, r * s, r * 2.7, 16), this.skin);
    this.links = [link(), link(), link()];
    this.links[2].scale.y = this.links[2].scale.z = 0.7;
    this.joints = [joint(1.45), joint(1.35), joint(1.05)];
    this.hand = new THREE.Mesh(new THREE.CylinderGeometry(0.075 * k, 0.09 * k, 0.05, 16).rotateZ(-Math.PI / 2), this.dark);
    this.turn.add(base, ring, ...this.links, ...this.joints, this.hand);
    this.group.add(this.turn);
    this.shoulder = 0.17 * k;
    this.tool = 0.16 * k;
  }

  // put the hand at [angle, reach, height, pitch] seen from the arm's own foot; pitch 0 = level, -PI/2 = pointing down
  reach([angle, out, up, pitch]) {
    const [a, b] = this.spec.arm, tx = Math.cos(pitch), tz = Math.sin(pitch);
    let x = out - this.tool * tx, z = up - this.tool * tz - this.shoulder;
    const far = Math.hypot(x, z) || 1e-6, d = clamp(far, Math.abs(a - b) + 0.05, a + b - 0.002);
    x *= d / far; z *= d / far;
    const lift = Math.atan2(z, x) + Math.acos(clamp((a * a + d * d - b * b) / (2 * a * d), -1, 1));
    const p = [[0, this.shoulder], [a * Math.cos(lift), this.shoulder + a * Math.sin(lift)], [x, z + this.shoulder]];
    p.push([p[2][0] + this.tool * tx, p[2][1] + this.tool * tz]);
    this.turn.rotation.z = angle;
    this.links.forEach((m, i) => {
      const [x0, z0] = p[i], [x1, z1] = p[i + 1];
      m.position.set((x0 + x1) / 2, 0, (z0 + z1) / 2);
      m.scale.x = Math.hypot(x1 - x0, z1 - z0);
      m.rotation.y = -Math.atan2(z1 - z0, x1 - x0);
    });
    this.joints.forEach((m, i) => m.position.set(p[i][0], 0, p[i][1]));
    this.hand.position.set(p[3][0] - 0.02 * tx, 0, p[3][1] - 0.02 * tz);
    this.hand.rotation.y = -pitch;
    this.tip = { angle, out: p[3][0], up: p[3][1], pitch };
  }

  // a point of the warehouse as the arm sees it
  toArm(r, [x, y, z], scale) {
    const c = Math.cos(r.yaw), s = Math.sin(r.yaw), dx = (x - r.x) / scale, dy = (y - r.y) / scale;
    const lx = dx * c + dy * s - this.spec.base, ly = -dx * s + dy * c;
    return [Math.atan2(ly, lx), Math.hypot(lx, ly), z / scale - this.spec.deck];
  }

  // show robot state r (Timeline.robotAt) with job = { kind, part, target, size, top }: what the arm is doing
  show(r, job, { scale = 1, rolled = 0, now = 0, calm = false }) {
    this.group.position.set(r.x, r.y, 0);
    this.group.rotation.z = r.yaw;
    this.group.scale.setScalar(scale);
    for (const w of this.wheels) w.rotation.y = rolled / this.spec.wheel[0];

    const k = this.spec.arm[0] / 0.66, seat = this.spec.seat - this.spec.base, h = (job.size?.[2] ?? 0.3) / scale;
    const fold = [0, 0.3 * k, 0.5 * k, -Math.PI / 2], carry = [0, seat, h + 0.012, -Math.PI / 2];
    const mix = (a, b, f) => { const e = ease(f); return [a[0] + wrap(b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e, a[2] + (b[2] - a[2]) * e, a[3] + (b[3] - a[3]) * e]; };
    let pose = r.holding ? carry : fold;
    this.lock = 0;
    if (job.target) {
      const [angle, out, up] = this.toArm(r, job.target, scale), half = job.size[0] / 2 / scale;
      const at = job.top ? [angle, out, up + h / 2, -Math.PI / 2] : [angle, out - half, up, 0];
      const near = job.top ? [angle, out, up + h / 2 + 0.3, -Math.PI / 2] : [angle, Math.max(0.25, out - half - 0.34), up + 0.06, 0];
      const p = job.part, [from, to, grab] = job.kind === 'PICK' ? [fold, carry, 0.55] : [carry, fold, 0.6];
      if (p < grab - 0.15) pose = mix(from, near, p / (grab - 0.15));
      else if (p < grab) pose = mix(near, at, (p - grab + 0.15) / 0.13);
      else if (p < grab + 0.17) pose = mix(at, near, (p - grab - 0.02) / 0.15);
      else pose = mix(near, to, (p - grab - 0.17) / (1 - grab - 0.17));
      this.lock = 1 - clamp(Math.abs(p - grab) / 0.12, 0, 1);
    } else if (job.kind === 'INSPECT') {
      pose = mix(fold, [Math.sin(job.part * Math.PI * 4) * 1.1, 0.55 * k, 0.55 * k, -0.5], Math.min(1, job.part * 6, (1 - job.part) * 6));
    }
    this.reach(pose);

    let look = LOOKS[r.mood] ?? 'open';
    if (look === 'open' && !calm && (now + this.id.length * 1.7) % 4.6 < 0.14) look = 'blink';
    if (this.faceMat.map !== faces[look]) this.faceMat.map = faces[look];
  }

  // where a box in the hand is, in the warehouse: { pos, yaw }
  inHand(r, size, scale) {
    const { angle, out, up, pitch } = this.tip, down = Math.min(1, -pitch / (Math.PI / 2)), half = (size[0] / 2 * (1 - down) + size[2] / 2 * down) / scale;
    const o = out + Math.cos(pitch) * half, z = up + Math.sin(pitch) * half + this.spec.deck;
    const lx = this.spec.base + Math.cos(angle) * o, ly = Math.sin(angle) * o, c = Math.cos(r.yaw), s = Math.sin(r.yaw);
    return { pos: [r.x + (lx * c - ly * s) * scale, r.y + (lx * s + ly * c) * scale, z * scale], yaw: r.yaw + angle };
  }

  theme(color, lamps) { this.skin.color.set(color); this.lamps = { ...lamps, color }; }
  glow(mood) {
    const l = this.lamps;
    this.lamp.color.set({ wait: l.wait, ask: l.wait, stuck: l.bad, off: l.off }[mood] ?? '#ffffff');
  }
}
