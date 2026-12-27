// The three robots as cartoon characters for the opening screen: rounder than on the map, with a head that turns,
// ears that lag behind, big eyes, and the same arm on the back. x is ahead, y left, z up.
import * as THREE from 'three';
import { clamp, wrap } from '../world.js';
import { drawn } from '../scene/shapes.js';

export const ease = v => { const x = clamp(v, 0, 1); return x * x * (3 - 2 * x); };
const mix = (a, b, f) => a + (b - a) * f;

// a box with round corners and edges, centred on 0
export function soft(l, w, h, r, seg = 4) {
  const g = new THREE.BoxGeometry(1, 1, 1, seg * 2 + 1, seg * 2 + 1, seg * 2 + 1), p = g.attributes.position, n = g.attributes.normal, uv = g.attributes.uv;
  r = Math.min(r, l / 2, w / 2, h / 2);
  const half = [l / 2, w / 2, h / 2], v = new THREE.Vector3(), face = new THREE.Vector3();
  for (let i = 0; i < p.count; i++) {
    v.fromBufferAttribute(p, i); face.fromBufferAttribute(n, i);
    const at = v.clone();
    v.normalize();
    p.setXYZ(i, Math.sign(at.x) * (half[0] - r) + v.x * r, Math.sign(at.y) * (half[1] - r) + v.y * r, Math.sign(at.z) * (half[2] - r) + v.z * r);
    n.setXYZ(i, v.x, v.y, v.z);
    // pictures keep their shape on the flat part of a side
    const [a, b, da, db] = Math.abs(face.x) > 0.5 ? [p.getY(i) * face.x, p.getZ(i), w, h] : Math.abs(face.y) > 0.5 ? [-p.getX(i) * face.y, p.getZ(i), l, h] : [p.getX(i), p.getY(i), l, w];
    uv.setXY(i, a / da + 0.5, b / db + 0.5);
  }
  return g;
}

// a limb of length `long` along x, thick at the ends and slim between
function limb(long, thick) {
  const at = [];
  for (let i = 0; i <= 14; i++) { const f = i / 14; at.push(new THREE.Vector2(thick * (0.74 + 0.26 * Math.cos(f * Math.PI * 2)), (f - 0.5) * long)); }
  return new THREE.LatheGeometry(at, 28).rotateZ(-Math.PI / 2);
}

const barrel = (r, w) => { const b = 0.18 * r, at = [[0, -w / 2], [r - b, -w / 2], [r - b * 0.3, -w / 2 + b * 0.3], [r, -w / 2 + b], [r, w / 2 - b], [r - b * 0.3, w / 2 - b * 0.3], [r - b, w / 2], [0, w / 2]]; return new THREE.LatheGeometry(at.map(p => new THREE.Vector2(...p)), 32); };

function ear(tall, wide, thick) {
  const s = new THREE.Shape(), w = wide / 2;
  s.moveTo(-w, 0); s.bezierCurveTo(-w * 1.05, tall * 0.5, -w * 0.45, tall, 0, tall); s.bezierCurveTo(w * 0.45, tall, w * 1.05, tall * 0.5, w, 0); s.closePath();
  const g = new THREE.ExtrudeGeometry(s, { depth: thick, bevelEnabled: true, bevelSize: 0.014, bevelThickness: 0.014, bevelSegments: 4, curveSegments: 14 });
  return g.translate(0, 0, -thick / 2).rotateX(Math.PI / 2).rotateZ(Math.PI / 2);
}

// all parts of a group that share a material become one, so a robot is drawn in a few strokes
function bake(group) {
  const kinds = new Map();
  for (const m of [...group.children]) if (m.isMesh) { m.updateMatrix(); kinds.set(m.material, [...(kinds.get(m.material) ?? []), m]); }
  for (const [material, list] of kinds) {
    const at = { position: [], normal: [], uv: [] }, index = []; let from = 0;
    for (const m of list) {
      const g = m.geometry.clone().applyMatrix4(m.matrix), n = g.attributes.position.count;
      for (const k in at) at[k].push(g.attributes[k].array);
      if (g.index) for (const i of g.index.array) index.push(i + from); else for (let i = 0; i < n; i++) index.push(i + from);
      from += n; group.remove(m);
    }
    const g = new THREE.BufferGeometry();
    for (const k in at) { const all = new Float32Array(at[k].reduce((s, a) => s + a.length, 0)); let o = 0; for (const a of at[k]) { all.set(a, o); o += a.length; } g.setAttribute(k, new THREE.BufferAttribute(all, k === 'uv' ? 2 : 3)); }
    g.setIndex(index); group.add(new THREE.Mesh(g, material));
  }
}

const LOOK = {
  husky1: { size: [1.02, 0.7, 0.27], deck: 0.53, wheel: [0.215, 0.18, 0.31, 0.37], head: [0.36, 0.66, 0.4], neck: [0.4, 0.55], base: -0.36, arm: [0.66, 0.6], fat: 1.1, seat: -0.03 },
  mir1: { size: [0.96, 0.72, 0.2], deck: 0.42, wheel: null, head: [0.33, 0.62, 0.35], neck: [0.36, 0.46], base: -0.33, arm: [0.66, 0.6], fat: 1.1, seat: -0.02 },
  jackal1: { size: [0.62, 0.44, 0.19], deck: 0.37, wheel: [0.15, 0.12, 0.2, 0.25], head: [0.28, 0.48, 0.32], neck: [0.25, 0.4], base: -0.24, arm: [0.42, 0.4], fat: 0.72, seat: 0.0 },
};

export class Actor {
  constructor(id) {
    const l = this.look = LOOK[id]; this.id = id;
    this.group = new THREE.Group(); this.body = new THREE.Group(); this.group.add(this.body);
    const paint = (color, more) => new THREE.MeshPhysicalMaterial({ color, roughness: 0.42, clearcoat: 0.85, clearcoatRoughness: 0.16, ...more });
    this.skin = paint('#fff'); this.deep = paint('#fff'); this.white = paint('#f3efe6'); this.steel = new THREE.MeshStandardMaterial({ color: '#aab2b8', roughness: 0.3, metalness: 0.85 });
    this.rubber = new THREE.MeshStandardMaterial({ color: '#24282d', roughness: 0.72 });
    this.lamp = new THREE.MeshBasicMaterial({ color: new THREE.Color(3.2, 3, 2.5) });
    this.wheels = []; this.ears = [];
    this.spring = {}; this.t = id.length * 1.7; this.cheer = 0; this.eyes = { x: 0, y: 0, open: 1, happy: 0, wide: 0, brow: 0 };
    this[id]();
    this.makeHead(); this.makeArm();
    for (const g of [this.body, this.head, this.hand, ...this.ears, ...this.joints, ...this.wheels]) bake(g);
    this.group.traverse(o => { if (o.isMesh) { o.castShadow = o.receiveShadow = true; o.userData.actor = this; } });
  }

  add(geometry, material, x = 0, y = 0, z = 0, to = this.body) { const m = new THREE.Mesh(geometry, material); m.position.set(x, y, z); to.add(m); return m; }

  roll() {
    const [r, w, dx, dy] = this.look.wheel, tyre = barrel(r, w), rim = barrel(r * 0.62, w * 1.06), cap = barrel(r * 0.2, w * 1.16), lug = soft(r * 0.2, w * 0.98, r * 0.22, 0.012, 1), bolt = barrel(r * 0.07, w * 1.13);
    for (const x of [-dx, dx]) for (const y of [-dy, dy]) {
      const wheel = new THREE.Group();
      this.add(tyre, this.rubber, 0, 0, 0, wheel); this.add(rim, this.white, 0, 0, 0, wheel); this.add(cap, this.skin, 0, 0, 0, wheel);
      for (let i = 0; i < 14; i++) { const a = i / 14 * Math.PI * 2, m = this.add(lug, this.rubber, Math.cos(a) * r, 0, Math.sin(a) * r, wheel); m.rotation.y = -a; }
      for (let i = 0; i < 5; i++) { const a = i / 5 * Math.PI * 2; this.add(bolt, this.steel, Math.cos(a) * r * 0.4, 0, Math.sin(a) * r * 0.4, wheel); }
      wheel.position.set(x, y, r + r * 0.09); this.wheels.push(wheel); this.group.add(wheel);
    }
  }

  // body, lower half, deck plate, bumpers and head lamps that all three share
  hull(low) {
    const [l, w, h] = this.look.size, top = this.look.deck;
    this.add(soft(l, w, h, h * 0.46), this.skin, 0, 0, top - h / 2);
    this.add(soft(l * 0.9, w * 0.86, h, h * 0.35), this.rubber, 0, 0, top - h * 0.5 - low);
    this.add(soft(l * 0.66, w * 0.76, 0.03, 0.014), this.white, -l * 0.13, 0, top + 0.004);
    for (const e of [-1, 1]) {
      this.add(barrel(h * 0.2, 0.05).rotateZ(Math.PI / 2), this.steel, l / 2 - 0.01, e * w * 0.31, top - h * 0.62);
      this.add(new THREE.SphereGeometry(h * 0.155, 16, 10).scale(0.5, 1, 1), this.lamp, l / 2 + 0.013, e * w * 0.31, top - h * 0.62);
    }
  }

  husky1() {
    this.roll(); this.hull(0.12);
    const [r, w, dx, dy] = this.look.wheel;
    for (const x of [-dx, dx]) for (const e of [-1, 1]) this.add(soft(r * 2.05, w * 0.95, 0.075, 0.037), this.deep, x, e * dy, r * 2.2 + 0.035);
    this.add(soft(0.09, 0.62, 0.1, 0.045), this.rubber, 0.53, 0, 0.27); this.add(soft(0.09, 0.62, 0.1, 0.045), this.rubber, -0.53, 0, 0.27);
    for (const e of [-1, 1]) this.ears.push(this.ear(0.2, 0.19, e * 0.2, e * 0.18));
  }

  mir1() {
    const [l, w] = this.look.size;
    this.hull(0.1);
    this.add(soft(l * 1.03, w * 1.03, 0.17, 0.08), this.white, 0, 0, 0.165);
    this.add(soft(l * 1.035, w * 1.035, 0.03, 0.015), this.lamp, 0, 0, 0.2);
    this.add(soft(l * 0.86, w * 0.86, 0.09, 0.04), this.rubber, 0, 0, 0.06);
    // round ear pieces and an aerial instead of ears
    this.trinkets = head => {
      for (const e of [-1, 1]) { this.add(barrel(0.1, 0.06), this.deep, -0.02, e * 0.325, 0, head); this.add(barrel(0.058, 0.08), this.white, -0.02, e * 0.33, 0, head); }
    };
    const rod = new THREE.Group();
    this.add(new THREE.CylinderGeometry(0.009, 0.013, 0.2, 10).rotateX(Math.PI / 2), this.steel, 0, 0, 0.1, rod); this.add(new THREE.SphereGeometry(0.034, 18, 12), this.skin, 0, 0, 0.215, rod);
    rod.position.set(-0.05, 0.17, 0.16); this.ears.push(rod);
  }

  jackal1() {
    this.roll(); this.hull(0.08);
    const [r, w, dx, dy] = this.look.wheel;
    for (const x of [-dx, dx]) for (const e of [-1, 1]) this.add(soft(r * 2, w * 0.95, 0.055, 0.027), this.deep, x, e * dy, r * 2.2 + 0.025);
    for (const e of [-1, 1]) this.ears.push(this.ear(0.28, 0.15, e * 0.15, e * 0.24));
  }

  ear(tall, wide, y, lean) {
    const g = new THREE.Group();
    this.add(ear(tall, wide, 0.035), this.skin, 0, 0, 0, g); this.add(ear(tall * 0.66, wide * 0.55, 0.03), this.white, 0.016, 0, tall * 0.08, g);
    g.position.set(-0.03, y, this.look.head[2] / 2 - 0.035); g.rotation.x = -lean; g.userData.lean = -lean;
    return g;
  }

  makeHead() {
    const { head: [d, w, h], neck, fat } = this.look, head = this.head = new THREE.Group();
    this.add(barrel(0.075 * fat, 0.16).rotateX(Math.PI / 2), this.steel, neck[0], 0, neck[1]);
    this.add(soft(d, w, h, h * 0.42, 6), this.skin, 0, 0, 0, head);
    this.add(soft(d * 0.4, w * 0.92, h * 0.88, h * 0.36, 6), this.white, d * 0.33, 0, 0, head);
    const canvas = document.createElement('canvas'); canvas.width = 384; canvas.height = 224; this.g = canvas.getContext('2d');
    this.screen = new THREE.CanvasTexture(canvas); this.screen.colorSpace = THREE.SRGBColorSpace; this.screen.anisotropy = 4;
    const glass = new THREE.MeshPhysicalMaterial({ color: '#0b0e13', roughness: 0.16, clearcoat: 1, clearcoatRoughness: 0.03, emissive: '#fff', emissiveMap: this.screen, emissiveIntensity: 1.15 });
    this.add(soft(d * 0.42, w * 0.82, h * 0.74, h * 0.3, 7), glass, d * 0.37, 0, 0, head);
    this.trinkets?.(head);
    for (const e of this.ears) head.add(e);
    head.position.set(neck[0], 0, neck[1] + 0.08 + h / 2); this.body.add(head);
  }

  makeArm() {
    const { arm: [a, b], base, deck, fat: k } = this.look, r = 0.062 * k;
    const turn = this.turn = new THREE.Group(); turn.position.set(base, 0, deck);
    this.shoulder = 0.19 * k; this.tool = 0.17 * k;
    this.add(barrel(0.125 * k, 0.12 * k).rotateX(Math.PI / 2), this.white, 0, 0, 0.05 * k, turn); this.add(barrel(0.112 * k, 0.05).rotateX(Math.PI / 2), this.skin, 0, 0, 0.125 * k, turn);
    this.links = [this.add(limb(a, r), this.white, 0, 0, 0, turn), this.add(limb(b, r * 0.88), this.white, 0, 0, 0, turn), this.add(limb(this.tool, r * 0.66), this.steel, 0, 0, 0, turn)];
    this.joints = [1.5, 1.36, 1.1].map((s, i) => { const g = new THREE.Group(); this.add(barrel(r * s, r * 2.9), this.skin, 0, 0, 0, g); this.add(barrel(r * s * 0.62, r * 3.15), i < 2 ? this.white : this.steel, 0, 0, 0, g); turn.add(g); return g; });
    this.hand = new THREE.Group();
    for (const [x, s] of [[-0.05, 0.6], [-0.03, 0.78], [-0.008, 1]]) this.add(barrel(0.092 * k * s, 0.026).rotateZ(Math.PI / 2), this.rubber, x, 0, 0, this.hand);
    turn.add(this.hand); this.body.add(turn);
  }

  // hand at [angle, reach, height, pitch] seen from the arm's own foot; pitch 0 is level, -PI/2 points down
  reach([angle, out, up, pitch]) {
    const [a, b] = this.look.arm, tx = Math.cos(pitch), tz = Math.sin(pitch);
    let x = out - this.tool * tx, z = up - this.tool * tz - this.shoulder;
    const far = Math.hypot(x, z) || 1e-6, d = clamp(far, Math.abs(a - b) + 0.05, a + b - 0.002);
    x *= d / far; z *= d / far;
    const lift = Math.atan2(z, x) + Math.acos(clamp((a * a + d * d - b * b) / (2 * a * d), -1, 1));
    const p = [[0, this.shoulder], [a * Math.cos(lift), this.shoulder + a * Math.sin(lift)], [x, z + this.shoulder]];
    p.push([p[2][0] + this.tool * tx, p[2][1] + this.tool * tz]);
    this.turn.rotation.z = angle;
    this.links.forEach((m, i) => { const [x0, z0] = p[i], [x1, z1] = p[i + 1]; m.position.set((x0 + x1) / 2, 0, (z0 + z1) / 2); m.rotation.y = -Math.atan2(z1 - z0, x1 - x0); });
    this.joints.forEach((m, i) => m.position.set(p[i][0], 0, p[i][1]));
    this.hand.position.set(p[3][0] - 0.01 * tx, 0, p[3][1] - 0.01 * tz); this.hand.rotation.y = -pitch;
    this.tip = { angle, out: p[3][0], up: p[3][1], pitch };
  }

  toArm([x, y, z]) {
    const { x: X, y: Y, yaw } = this.at, c = Math.cos(yaw), s = Math.sin(yaw), dx = x - X, dy = y - Y, lx = dx * c + dy * s - this.look.base, ly = -dx * s + dy * c;
    return [Math.atan2(ly, lx), Math.hypot(lx, ly), z - this.look.deck];
  }

  // the arm at `part` (0-1) of picking from or putting on `target`, or resting, with or without a box
  work({ kind, part = 0, target, size, holding }) {
    const { arm, base, seat } = this.look, k = arm[0] / 0.66, fold = [0, 0.32 * k, 0.56 * k, -Math.PI / 2], carry = [0, seat - base, size[2] + 0.02, -Math.PI / 2];
    const go = (a, b, f) => { const e = ease(f); return [a[0] + wrap(b[0] - a[0]) * e, mix(a[1], b[1], e), mix(a[2], b[2], e), mix(a[3], b[3], e)]; };
    this.lock = 0;
    if (!target) return this.pose = holding ? carry : fold;
    const [angle, out, up] = this.toArm(target), at = [angle, out, up + size[2] / 2, -Math.PI / 2], near = [angle, out, up + size[2] / 2 + 0.34, -Math.PI / 2];
    const [from, to, grab] = kind === 'PICK' ? [fold, carry, 0.55] : [carry, fold, 0.6];
    this.lock = 1 - clamp(Math.abs(part - grab) / 0.12, 0, 1);
    return this.pose = part < grab - 0.15 ? go(from, near, part / (grab - 0.15)) : part < grab ? go(near, at, (part - grab + 0.15) / 0.13)
      : part < grab + 0.17 ? go(at, near, (part - grab - 0.02) / 0.15) : go(near, to, (part - grab - 0.17) / (1 - grab - 0.17));
  }

  inHand(size) {
    const { angle, out, up } = this.tip, lx = this.look.base + Math.cos(angle) * out, ly = Math.sin(angle) * out, { x, y, yaw } = this.at, c = Math.cos(yaw), s = Math.sin(yaw);
    return { pos: [x + lx * c - ly * s, y + lx * s + ly * c, up - size[2] / 2 + this.look.deck + this.lift], yaw: yaw + angle };
  }

  // a value that swings after its goal
  swing(name, goal, dt, stiff = 120, damp = 13) {
    const s = this.spring[name] ??= { v: goal, d: 0 };
    for (let i = 0, h = dt / 2; i < 2; i++) { s.d += ((goal - s.v) * stiff - s.d * damp) * h; s.v += s.d * h; }
    return s.v;
  }

  // at: { x, y, yaw }; see: the point it looks at; mood: calm, busy, happy, scared, sleep, off
  act(dt, { at, see, mood = 'calm', rolled = 0, speed = 0, calm = false }) {
    this.at = at; this.t += dt; this.cheer = Math.max(0, this.cheer - dt);
    const t = this.t, joy = this.cheer > 0, c = this.cheer, { neck, head: size } = this.look;
    const jump = joy ? Math.abs(Math.sin((1.6 - c) * Math.PI * 1.9)) * Math.min(1, c * 1.4) : 0;
    this.lift = jump * 0.17;
    this.group.position.set(at.x, at.y, this.lift); this.group.rotation.z = at.yaw;
    const breath = calm ? 0 : Math.sin(t * 2.1) * 0.006, squash = this.swing('squash', joy ? (jump - 0.45) * 0.13 : 0, dt, 260, 18);
    this.body.scale.set(1 - squash * 0.5, 1 - squash * 0.5, 1 + squash + breath);
    this.body.rotation.y = this.swing('tip', clamp(-speed * 0.045, -0.09, 0.09), dt, 90, 9);
    for (const w of this.wheels) w.rotation.y = rolled / this.look.wheel[0];

    // the head turns towards what it sees, the ears come after
    const s = Math.sin(at.yaw), k = Math.cos(at.yaw), dx = see[0] - at.x, dy = see[1] - at.y, ax = dx * k + dy * s - neck[0], ay = -dx * s + dy * k, az = see[2] - neck[1] - size[2] / 2;
    const yaw = Math.atan2(ay, Math.max(0.12, ax)), pitch = -Math.atan2(az, Math.hypot(ax, ay));
    const hy = this.swing('yaw', clamp(yaw * 0.72, -0.95, 0.95), dt, 46, 11), hp = this.swing('pitch', clamp(pitch * 0.6, -0.42, 0.36) + (joy ? -0.12 : ['off', 'sleep'].includes(mood) ? 0.3 : 0), dt, 60, 12);
    const roll = this.swing('roll', joy ? Math.sin(c * 9) * 0.2 : mood === 'scared' ? 0.05 : Math.sin(t * 0.7) * 0.05 + hy * 0.12, dt, 60, 10);
    this.head.rotation.set(roll, hp, hy, 'ZYX');
    this.head.position.z = neck[1] + 0.08 + size[2] / 2 + breath * 1.5;
    const flap = this.swing('flap', this.spring.pitch.d * 0.1 + (['scared', 'off', 'sleep'].includes(mood) ? 0.5 : joy ? -0.15 : 0) - speed * 0.12, dt, 150, 8), sway = this.swing('sway', -this.spring.yaw.d * 0.12, dt, 150, 8);
    this.ears.forEach((e, i) => { e.rotation.y = -flap; e.rotation.x = (e.userData.lean ?? 0) + sway + (!calm && Math.sin(t * 0.9 + i * 2.4) > 0.985 ? 0.16 : 0); });

    this.lamp.color.setRGB(3.2, 3, 2.5).multiplyScalar(['off', 'sleep'].includes(mood) ? 0.12 : 1);
    const e = this.eyes, f = 1 - Math.exp(-dt * 16), want = { x: clamp((yaw - hy) * 1.5, -1, 1), y: clamp((pitch - hp) * 1.6, -1, 1), happy: joy || mood === 'happy' ? 1 : 0, wide: mood === 'scared' ? 1 : 0, brow: mood === 'scared' ? -1 : mood === 'busy' ? 0.55 : 0, open: ['off', 'sleep'].includes(mood) ? 0 : mood === 'busy' ? 0.8 : 1 };
    for (const n in want) e[n] += (want[n] - e[n]) * f;
    const blink = calm || joy ? 1 : clamp(Math.abs((t % 3.9) - 0.12) / 0.09, 0, 1);
    this.face(blink);
  }

  face(blink) {
    const { g, eyes: e } = this, W = 384, H = 224, key = [e.x, e.y, e.open, e.happy, e.wide, e.brow, blink].map(v => v.toFixed(2)).join();
    if (key === this.drawnAs) return;
    this.drawnAs = key;
    g.fillStyle = '#05070a'; g.fillRect(0, 0, W, H);
    const rx = 47 + e.wide * 5, ry = (57 + e.wide * 9);
    for (const side of [-1, 1]) {
      const cx = W / 2 + side * 79 + e.x * 9, cy = 94 + e.y * 7;
      g.save();
      const open = Math.max(0.05, Math.min(1, e.open) * blink);
      g.translate(cx, cy); g.scale(1, mix(0.06, 1, open));
      g.beginPath(); g.ellipse(0, 0, rx, ry, 0, 0, 7); g.clip();
      g.fillStyle = '#f7f4ea'; g.fillRect(-90, -90, 180, 180);
      const px = e.x * 17 - side * 5, py = e.y * 18, r = 31 - e.wide * 9;
      g.fillStyle = this.color ?? '#888'; g.beginPath(); g.arc(px, py, r, 0, 7); g.fill();
      g.fillStyle = '#0a0d12'; g.beginPath(); g.arc(px, py, r * 0.72, 0, 7); g.fill();
      g.fillStyle = '#fff'; g.beginPath(); g.arc(px - r * 0.32, py - r * 0.42, r * 0.3, 0, 7); g.fill(); g.beginPath(); g.arc(px + r * 0.36, py + r * 0.36, r * 0.13, 0, 7); g.fill();
      g.fillStyle = '#05070a';
      if (Math.abs(e.brow) > 0.03) { const b = e.brow; g.beginPath(); g.moveTo(-90, -120); g.lineTo(90, -120); g.lineTo(90, -ry * 0.78 - b * side * 20); g.lineTo(-90, -ry * 0.78 + b * side * 20); g.fill(); }
      if (e.happy > 0.02) { g.beginPath(); g.ellipse(0, mix(ry * 2.4, ry * 1.02, e.happy), rx * 1.5, ry * 1.12, 0, 0, 7); g.fill(); }
      g.restore();
    }
    // mouth: a small line that becomes an open smile, or a small o
    const my = 178 + e.y * 5, mx = W / 2 + e.x * 9; g.strokeStyle = '#f7f4ea'; g.fillStyle = '#f7f4ea'; g.lineWidth = 7; g.lineCap = g.lineJoin = 'round';
    if (e.wide > 0.4) { g.beginPath(); g.ellipse(mx, my, 10, 12 * e.wide, 0, 0, 7); g.stroke(); }
    else { const w = mix(17, 28, e.happy), d = mix(8, 25, e.happy); g.beginPath(); g.moveTo(mx - w, my - 4); g.quadraticCurveTo(mx, my - 4 + d, mx + w, my - 4); if (e.happy > 0.5) { g.closePath(); g.fill(); } g.stroke(); }
    this.screen.needsUpdate = true;
  }

  theme(color) { this.color = color; this.skin.color.set(color); this.deep.color.set(color).multiplyScalar(0.72); this.drawnAs = ''; }
}

// cartons with tape and a label
export function carton(tint = '#dba767') {
  const map = drawn(256, 256, (g, w, h) => {
    g.fillStyle = '#fff'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 900; i++) { g.fillStyle = `rgba(110,70,20,${Math.random() * 0.05})`; g.fillRect(Math.random() * w, Math.random() * h, 1 + Math.random() * 26, 1); }
    g.fillStyle = 'rgba(255,238,196,.55)'; g.fillRect(0, h * 0.41, w, h * 0.17); g.fillStyle = 'rgba(120,76,24,.28)'; g.fillRect(0, h * 0.41, w, 2); g.fillRect(0, h * 0.58, w, 2);
    g.fillStyle = '#fffdf6'; g.beginPath(); g.roundRect(w * 0.54, h * 0.1, w * 0.36, h * 0.24, 5); g.fill();
    g.fillStyle = '#2a2116'; for (let i = 0; i < 9; i++) g.fillRect(w * (0.575 + i * 0.033), h * 0.14, i % 3 ? 3 : 6, h * 0.16);
    g.strokeStyle = 'rgba(92,58,18,.62)'; g.lineWidth = 6; g.lineCap = 'round';
    for (const x of [0.13, 0.27]) { g.beginPath(); g.moveTo(w * x, h * 0.92); g.lineTo(w * x, h * 0.72); g.moveTo(w * (x - 0.045), h * 0.77); g.lineTo(w * x, h * 0.71); g.lineTo(w * (x + 0.045), h * 0.77); g.stroke(); }
  });
  return new THREE.MeshStandardMaterial({ map, color: tint, roughness: 0.78 });
}
