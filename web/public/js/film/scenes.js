// Small film sets for the side panels, drawn live with the same characters as the opening screen:
// a line of machines a mission passes through, a room for each robot, and one wide shot of what happens now.
import * as THREE from 'three';
import { clamp } from '../world.js';
import { drawn } from '../scene/shapes.js';
import { icon } from '../ui/dom.js';
import { Actor, carton, ease, soft } from './cast.js';

export const PAINT = { light: { husky1: '#ff7426', mir1: '#1f7ff0', jackal1: '#00bd95' }, dark: { husky1: '#ff8a35', mir1: '#3f98ff', jackal1: '#1fd3a8' } };
const SIZE = [0.4, 0.46, 0.32], IDS = ['husky1', 'mir1', 'jackal1'];
const MOOD = { drive: 'calm', idle: 'calm', wait: 'calm', work: 'busy', ask: 'scared', stuck: 'scared', off: 'off', happy: 'happy' };
const std = (color, roughness = 0.6, more) => new THREE.MeshStandardMaterial({ color, roughness, ...more });
const gloss = color => new THREE.MeshPhysicalMaterial({ color, roughness: 0.42, clearcoat: 0.8, clearcoatRoughness: 0.2 });

// one drawing surface laid over a panel; every set is drawn in its own rectangle
class Surface {
  constructor() {
    const r = this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    r.domElement.className = 'shots'; r.domElement.setAttribute('aria-hidden', 'true');
    r.autoClear = false; r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFShadowMap; r.toneMapping = THREE.ACESFilmicToneMapping;
    const room = new THREE.Scene(); room.background = new THREE.Color('#8b8890');
    const lamp = (x, y, z, w, h, c, k) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(c).multiplyScalar(k), side: THREE.DoubleSide })); m.position.set(x, y, z); m.lookAt(0, 0, 0); room.add(m); };
    lamp(3, 6, 4, 4, 3, '#fff0d4', 8); lamp(-6, 3, 3, 2.5, 4, '#cfe2ff', 3); lamp(0, 3, -7, 6, 3, '#ffffff', 2);
    const maker = new THREE.PMREMGenerator(r); this.shine = maker.fromScene(room, 0.03).texture; maker.dispose();
  }

  stage(size, sharp = 1024) {
    const scene = new THREE.Scene(), root = new THREE.Group(), sun = new THREE.DirectionalLight('#fff0d8', 3);
    scene.environment = this.shine; scene.environmentIntensity = 0.45;
    root.rotation.x = -Math.PI / 2; scene.add(root);
    sun.position.set(2.6, 6, 4.2); sun.castShadow = true; sun.shadow.mapSize.set(sharp, sharp); sun.shadow.normalBias = 0.02; sun.shadow.radius = 4;
    Object.assign(sun.shadow.camera, { left: -size, right: size, top: size, bottom: -size, near: 1, far: 16 });
    const rim = new THREE.DirectionalLight('#a9c6ff', 1.6); rim.position.set(-3, 3, -5);
    scene.add(sun, rim, new THREE.HemisphereLight('#fff6e8', '#b59a7a', 0.5));
    return { scene, root, sun };
  }

  add(root, geometry, material, x = 0, y = 0, z = 0) { const m = new THREE.Mesh(geometry, material); m.position.set(x, y, z); m.castShadow = m.receiveShadow = true; root.add(m); return m; }

  // rectangles in the pixels of the panel; corners are cut round
  fit(wide, tall, rects) {
    const r = this.renderer;
    if (this.wide !== wide || this.tall !== tall) { this.wide = wide; this.tall = tall; r.setPixelRatio(Math.min(2, devicePixelRatio || 1)); r.setSize(wide, tall); }
    this.fresh = true; this.clear();
    r.domElement.style.clipPath = `path("${rects.map(({ x, y, w, h, round = 16 }) => `M${x + round} ${y}h${w - 2 * round}a${round} ${round} 0 0 1 ${round} ${round}v${h - 2 * round}a${round} ${round} 0 0 1 ${-round} ${round}h${2 * round - w}a${round} ${round} 0 0 1 ${-round} ${-round}v${2 * round - h}a${round} ${round} 0 0 1 ${round} ${-round}z`).join('')}")`;
  }

  shoot({ x, y, w, h }, scene, camera) {
    const r = this.renderer; r.setScissorTest(true); r.setViewport(x, this.tall - y - h, w, h); r.setScissor(x, this.tall - y - h, w, h); r.clear(); r.render(scene, camera);
  }

  clear() { const r = this.renderer; r.setScissorTest(false); r.clear(); }
}

// a floor that curves up into a wall, seen from the front
function cove(wide, deep, tall, curve = 0.9) {
  const at = [[-3, 0]]; for (let i = 0; i <= 12; i++) { const a = i / 12 * Math.PI / 2; at.push([deep - curve + Math.sin(a) * curve, curve - Math.cos(a) * curve]); } at.push([deep, tall]);
  const p = [], n = [];
  for (let i = 0; i < at.length - 1; i++) { const [a, b] = [at[i], at[i + 1]], q = [[-wide, ...a], [wide, ...a], [wide, ...b], [-wide, ...a], [wide, ...b], [-wide, ...b]]; p.push(...q.flat()); }
  const g = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); g.computeVertexNormals(); return g;
}

const ribs = () => { const t = drawn(64, 64, (g, w, h) => { g.fillStyle = '#353b41'; g.fillRect(0, 0, w, h); g.fillStyle = '#23282d'; g.fillRect(0, 0, 12, h); g.fillStyle = '#4b535c'; g.fillRect(12, 0, 4, h); }, { repeat: true }); return t; };

// ---- right panel: the line of machines and the robots' rooms

const GLYPH = { mission: 'note', planner: 'plan', rules: 'rules', dispatch: 'hand', supervisor: 'help' };
const TONE = { off: ['#2a3040', '#8590a8'], on: ['#ffcb05', '#1c2125'], done: ['#f7f1e2', '#1c2125'], bad: ['#d8362a', '#ffffff'] };
const HOUSE = { mission: '#f28a2e', planner: '#2f9e8f', rules: '#3b7ddd', dispatch: '#e2574c', supervisor: '#8a63d2' };

export class Bays extends Surface {
  constructor({ calm = false } = {}) {
    super(); this.calm = calm; this.at = 0; this.card = carton();
    this.rooms(); this.machines(); this.theme(false);
  }

  theme(dark) {
    this.dark = dark; this.fresh = true;
    for (const id of IDS) this.actors[id].theme(PAINT[dark ? 'dark' : 'light'][id]);
    this.bay.scene.environmentIntensity = this.row.scene.environmentIntensity = dark ? 0.36 : 0.5;
    this.bay.sun.intensity = this.row.sun.intensity = dark ? 2.5 : 3;
    this.row.wall.material.color.set(dark ? '#27305a' : '#f0d9ac');
  }

  rooms() {
    const b = this.bay = this.stage(2.2); b.wall = this.add(b.root, cove(7, 1.9, 5), std('#fff', 0.85, { side: THREE.DoubleSide })); b.wall.castShadow = false;
    b.root.add(b.pad = new THREE.Group());
    this.belt = ribs(); this.belt.repeat.set(11, 1);
    this.add(b.pad, soft(1.7, 1.04, 0.12, 0.05), gloss('#f5c400'), 0, 0, 0.05); this.add(b.pad, new THREE.PlaneGeometry(1.62, 0.8), std('#fff', 0.75, { map: this.belt }), 0, 0, 0.114).castShadow = false;
    // a shelf and a lamp in the back of the room
    b.rack = new THREE.Group(); b.root.add(b.rack);
    const post = std('#2b5fa8'), beam = std('#f0862c');
    for (const x of [-4.75, -2.85, -0.95, 0.95, 2.85, 4.75]) this.add(b.rack, soft(0.09, 0.09, 2.6, 0.03), post, x, 1.2, 1.3);
    for (const side of [-3.8, -1.9, 0, 1.9, 3.8]) for (const z of [0.95, 1.75]) { this.add(b.rack, soft(1.98, 0.5, 0.07, 0.025), beam, side, 1.25, z); for (const [x, w, h] of [[-0.62, 0.42, 0.36], [-0.12, 0.36, 0.5], [0.5, 0.52, 0.4]]) this.add(b.rack, soft(w, 0.4, h, 0.02, 2), this.card, side + (z > 1 ? -x : x), 1.22, z + 0.035 + h / 2); }
    this.actors = Object.fromEntries(IDS.map(id => { const a = new Actor(id); a.group.visible = false; b.root.add(a.group); return [id, a]; }));
    this.box = this.add(b.root, soft(...SIZE, 0.018, 2), this.card);
    this.lens = new THREE.PerspectiveCamera(25, 1, 0.1, 30);
  }

  // five machines, one unit apart, so each stands above its name
  machines() {
    const r = this.row = this.stage(3.2, 1024), dark = std('#2b3036', 0.6), steel = std('#b4bcc2', 0.3, { metalness: 0.7 }), cream = gloss('#f6f0e0'), yellow = gloss('#f5c400');
    r.wall = this.add(r.root, cove(12, 1.3, 5, 0.5), std('#fff', 0.9, { side: THREE.DoubleSide })); r.wall.castShadow = false;
    this.rail = ribs(); this.rail.repeat.set(52, 1);
    this.add(r.root, soft(9, 0.44, 0.16, 0.05), yellow, 0, -0.56, 0.1); this.add(r.root, new THREE.PlaneGeometry(9, 0.33), std('#fff', 0.75, { map: this.rail }), 0, -0.56, 0.183).castShadow = false;
    this.parcel = this.add(r.root, soft(0.21, 0.21, 0.18, 0.014, 2), this.card, -2, -0.58, 0.275);
    this.units = Object.keys(GLYPH).map((id, i) => {
      const g = new THREE.Group(), skin = gloss(HOUSE[id]), lamp = new THREE.MeshBasicMaterial(), top = new THREE.Group(); g.position.set(i - 2, 0.12, 0); r.root.add(g);
      this.add(g, soft(0.66, 0.4, 0.62, 0.1), skin, 0, 0, 0.36); this.add(g, soft(0.72, 0.46, 0.1, 0.045), dark, 0, 0, 0.05); this.add(g, soft(0.52, 0.06, 0.44, 0.03), cream, 0, -0.19, 0.38);
      const canvas = document.createElement('canvas'); canvas.width = canvas.height = 128;
      const picture = new THREE.CanvasTexture(canvas); picture.colorSpace = THREE.SRGBColorSpace;
      const screen = this.add(g, new THREE.PlaneGeometry(0.42, 0.36).rotateX(Math.PI / 2), new THREE.MeshBasicMaterial({ map: picture, toneMapped: false }), 0, -0.2215, 0.38); screen.castShadow = false;
      this.add(g, new THREE.SphereGeometry(0.026, 14, 10), lamp, 0.27, -0.2, 0.62);
      top.position.z = 0.66; g.add(top);
      if (id === 'mission') { for (const e of [-1, 0, 1]) this.add(top, soft(0.3, 0.22, 0.02, 0.008, 1), cream, e * 0.02, 0, 0.03 + (e + 1) * 0.024).rotation.z = e * 0.16; }
      if (id === 'planner') { for (const [x, z, c] of [[-0.14, 0.13, cream], [0.14, 0.13, cream], [0, 0.27, yellow]]) { this.add(top, new THREE.SphereGeometry(0.058, 18, 12), c, x, 0, z); } for (const e of [-1, 1]) this.add(top, new THREE.CylinderGeometry(0.014, 0.014, 0.2, 8), steel, e * 0.07, 0, 0.2).rotation.set(Math.PI / 2, 0, e * 0.78, 'ZYX'); this.add(top, new THREE.CylinderGeometry(0.02, 0.02, 0.12, 8).rotateX(Math.PI / 2), steel, -0.14, 0, 0.05); this.add(top, new THREE.CylinderGeometry(0.02, 0.02, 0.12, 8).rotateX(Math.PI / 2), steel, 0.14, 0, 0.05); }
      if (id === 'rules') { this.add(top, soft(0.36, 0.1, 0.07, 0.03), cream, 0, 0, 0.24); for (const e of [-1, 1]) this.add(top, soft(0.06, 0.1, 0.24, 0.025), cream, e * 0.15, 0, 0.11); }
      if (id === 'dispatch') { this.add(top, new THREE.CylinderGeometry(0.025, 0.035, 0.16, 12).rotateX(Math.PI / 2), steel, 0, 0, 0.06); const dish = this.add(top, new THREE.SphereGeometry(0.16, 24, 10, 0, 7, 0, 1.05), std('#f6f0e0', 0.5, { side: THREE.DoubleSide }), 0, -0.05, 0.2); dish.geometry.translate(0, -0.12, 0); dish.rotation.x = 0.9 + Math.PI; this.add(top, new THREE.SphereGeometry(0.028, 12, 8), yellow, 0, -0.12, 0.26); }
      if (id === 'supervisor') { this.add(top, new THREE.CylinderGeometry(0.1, 0.11, 0.05, 24).rotateX(Math.PI / 2), dark, 0, 0, 0.03); this.add(top, new THREE.SphereGeometry(0.085, 20, 12), lamp, 0, 0, 0.09); }
      return { id, g, top, screen, canvas, picture, lamp, state: '', hop: 0 };
    });
    this.eye = new THREE.OrthographicCamera(-2.5, 2.5, 1, -1, 0.1, 40); this.eye.position.set(0, 3.1, 9);
  }

  // the picture on a machine's screen
  face(u, state) {
    if (u.state === state) return;
    const [back, ink] = TONE[state] ?? TONE.off, g = u.canvas.getContext('2d'), art = icon(GLYPH[u.id], 96); if (u.state) u.hop = 1;
    u.state = state; u.lamp.color.set({ on: '#ffcb05', done: '#49e08b', bad: '#ff4a3c' }[state] ?? '#59627a').multiplyScalar(state === 'off' ? 1 : 1.7);
    g.fillStyle = back; g.fillRect(0, 0, 128, 128);
    g.save(); g.translate(20, 14); g.scale(4.6, 5); g.strokeStyle = g.fillStyle = ink; g.lineWidth = 1.9; g.lineCap = g.lineJoin = 'round';
    for (const e of art.children) {
      const n = k => Number(e.getAttribute(k) ?? 0), p = e.tagName === 'path' ? new Path2D(e.getAttribute('d')) : new Path2D();
      if (e.tagName === 'circle') p.arc(n('cx'), n('cy'), n('r'), 0, 7); if (e.tagName === 'rect') p.roundRect(n('x'), n('y'), n('width'), n('height'), n('rx'));
      g.stroke(p); if (e.getAttribute('fill') === 'currentColor') g.fill(p);
    }
    g.restore(); u.picture.needsUpdate = true;
  }

  // line: { x, y, w, h, states, at }; list of { state, rests, rolled, x, y, w, h }.
  // One picture at a time, in turn, so the page stays smooth; all of them when something changed at once.
  draw(line, list, now) {
    const all = this.calm || this.fresh, turn = this.turn = ((this.turn ?? -1) + 1) % (list.length + 1), past = this.past ??= {};
    const since = id => { const dt = clamp(now - (past[id] ?? now), 0, 0.12); past[id] = now; return dt; };
    if (all || turn === 0) this.line(line, now, since('line'));
    list.forEach((a, i) => { if (all || turn === i + 1 && !(a.rests && now - past[a.state.id] < 0.25)) this.room(a, now, since(a.state.id)); });
    this.fresh = false;
  }

  line(line, now, dt) {
    for (const u of this.units) {
      this.face(u, line.states[u.id]); u.hop = Math.max(0, u.hop - dt * 2.2);
      const jump = this.calm ? 0 : Math.sin(u.hop * Math.PI) * u.hop, on = u.state === 'on' && !this.calm;
      u.g.position.z = jump * 0.12; u.g.scale.set(1 - jump * 0.05, 1 - jump * 0.05, 1 + jump * 0.1);
      u.top.rotation.z = on ? (u.id === 'dispatch' ? Math.sin(now * 1.6) * 0.9 : u.id === 'planner' ? now * 1.4 : 0) : 0; u.top.position.z = 0.66 + (on && u.id === 'mission' ? Math.abs(Math.sin(now * 2)) * 0.03 : 0);
    }
    const was = this.at; this.at += clamp(line.at - this.at, -dt * 2.4, dt * 2.4) || 0; if (this.calm) this.at = line.at;
    this.rail.offset.x -= (this.at - was) * 52 / 9; this.parcel.position.x = this.at - 2; this.parcel.position.z = 0.275 + (this.calm ? 0 : Math.abs(Math.sin(this.at * Math.PI)) * 0.05); this.parcel.rotation.z = line.bad ? 0.5 : 0.12;
    const half = 2.5 * line.h / line.w; Object.assign(this.eye, { top: half, bottom: -half }); this.eye.lookAt(0, 0.4, 0); this.eye.updateProjectionMatrix(); this.shoot(line, this.row.scene, this.eye);
  }

  room({ state, rests, rolled, x, y, w, h }, now, dt) {
    const b = this.bay, { id } = state, actor = this.actors[id], small = id === 'jackal1', off = state.mood === 'off', alarm = ['ask', 'stuck'].includes(state.mood), tone = PAINT[this.dark ? 'dark' : 'light'][id];
    for (const k of IDS) this.actors[k].group.visible = k === id;
    const back = off || rests ? (this.dark ? '#3a4058' : '#c9ccd2') : alarm ? '#d8362a' : tone, c = b.wall.material.color.set(back);
    if (!alarm) c.lerp(new THREE.Color(this.dark ? '#1a2146' : '#fff3dc'), this.dark ? 0.5 : off || rests ? 0.4 : 0.1);
    b.scene.background = c.clone();
    const yaw = -Math.PI / 2 + 0.62, moving = state.mood === 'drive', was = actor.went ?? rolled, speed = dt ? clamp((rolled - was) / dt, 0, 4) : 0; actor.went = rolled;
    b.pad.rotation.z = yaw; this.belt.offset.x = (rolled / 0.147) % 1; b.rack.visible = w > 90;
    const look = off ? [Math.cos(yaw), -2, -0.6] : state.mood === 'wait' ? [3, -1.4, 0.9] : state.mood === 'work' ? [-1.4, -0.7, 0.7] : moving ? [Math.cos(yaw) * 3, -3, 0.75] : [Math.sin(now * 0.5) * 0.9, -4, 1];
    const step = Math.min(dt, 0.1); if (this.calm) for (let i = 0; i < 40; i++) actor.act(0.03, { at: { x: 0, y: 0, yaw }, see: look, mood: MOOD[state.mood] ?? 'calm', calm: true, rolled });
    actor.act(step, { at: { x: 0, y: 0, yaw }, see: look, mood: rests ? 'sleep' : MOOD[state.mood] ?? 'calm', rolled, speed: moving ? 0.3 : 0, calm: this.calm });
    actor.group.position.z += 0.115 + (moving && !this.calm ? Math.abs(Math.sin(rolled * 7)) * 0.012 : 0);
    const part = this.calm ? 0.45 : 0.32 + 0.24 * (0.5 - 0.5 * Math.cos(now * 1.7)), size = small ? [0.26, 0.28, 0.22] : SIZE, job = state.mood === 'work' && !state.holding ? { kind: 'PICK', part, target: [-0.62, -0.42, 0.35] } : {};
    actor.reach(actor.work({ ...job, size, holding: state.holding }));
    this.box.visible = !!state.holding;
    if (state.holding) { const hand = actor.inHand(size); this.box.position.set(hand.pos[0], hand.pos[1], hand.pos[2] + 0.115); this.box.rotation.z = hand.yaw; this.box.scale.set(...size.map((v, i) => v / SIZE[i])); }
    const cam = this.lens, need = small ? 1.35 : 2.05, wide = small ? 1.02 : 1.75, tan = Math.tan(12.5 * Math.PI / 180); cam.aspect = w / h; cam.updateProjectionMatrix();
    const far = Math.max(need / 2 / tan, wide / 2 / tan / cam.aspect); cam.position.set(0, far * 0.2 + 0.62, far); cam.lookAt(0, small ? 0.62 : 0.86, 0);
    this.shoot({ x, y, w, h }, b.scene, cam);
  }
}

// ---- left panel: one wide shot that follows the robot that is busy

export class Shot extends Surface {
  constructor({ calm = false } = {}) {
    super(); this.calm = calm; this.last = 0; this.went = 0; this.card = carton();
    const s = this.set = this.stage(3.4); s.root.position.set(0, 0, 0);
    s.floor = this.add(s.root, new THREE.PlaneGeometry(40, 14), std('#fff', 0.5), 0, 3); s.back = this.add(s.root, new THREE.PlaneGeometry(40, 9).rotateX(Math.PI / 2), std('#fff', 0.9), 0, 6.5, 4.5);
    s.floor.castShadow = s.back.castShadow = false;
    this.lane = new THREE.Group(); this.far = new THREE.Group(); this.near = new THREE.Group(); s.root.add(this.lane, this.far, this.near);
    for (let i = -7; i < 8; i++) this.add(this.lane, new THREE.PlaneGeometry(0.62, 0.09), std('#f5c400', 0.6), i * 1.2, -0.85, 0.004).castShadow = false;
    // racks that repeat every four metres
    const tints = ['#dba767', '#e8bd82', '#c98f52', '#5aa7a7', '#e57f4a'].map(c => carton(c));
    for (let i = -3; i < 4; i++) {
      const x = i * 4;
      for (const e of [-1.7, 0, 1.7]) this.add(this.far, soft(0.12, 0.12, 4.4, 0.03, 1), std('#2b5fa8', 0.5), x + e, 2.1, 2.2);
      for (const z of [0.25, 1.35, 2.45]) { this.add(this.far, soft(3.5, 0.75, 0.13, 0.03, 1), std('#f0862c', 0.5), x, 2.35, z); for (let k = 0; k < 6; k++) { const q = (k * 7 + z * 10 + 3) % 5, h = 0.42 + (q % 3) * 0.13; if ((k + Math.round(z * 3)) % 5) this.add(this.far, soft(0.46, 0.5, h, 0.025, 1), tints[Math.floor(q)], x - 1.4 + k * 0.56, 2.3, z + 0.07 + h / 2); } }
      this.add(this.far, soft(1.5, 0.1, 1.05, 0.05), new THREE.MeshBasicMaterial({ color: '#fff' }), x + 0.2, 6.4, 5.1).userData.pane = true;
    }
    this.actors = Object.fromEntries(IDS.map(id => { const a = new Actor(id); s.root.add(a.group); return [id, a]; }));
    this.box = this.add(s.root, soft(...SIZE, 0.018, 2), this.card);
    this.shelf = new THREE.Group(); s.root.add(this.shelf);
    this.add(this.shelf, soft(0.78, 0.7, 0.09, 0.035), gloss('#f5c400'), 0, 0, 0.62); for (const x of [-0.3, 0.3]) this.add(this.shelf, soft(0.09, 0.5, 0.6, 0.03), std('#2b3036'), x, 0, 0.3); this.add(this.shelf, soft(...SIZE, 0.018, 2), this.card, 0, 0, 0.665 + 0.16);
    this.lens = new THREE.PerspectiveCamera(24, 2, 0.1, 40); this.theme(false);
  }

  theme(dark) {
    const s = this.set; this.fresh = true;
    s.floor.material.color.set(dark ? '#5b5f86' : '#cfc6b4'); s.back.material.color.set(dark ? '#3a4378' : '#f1cf90'); s.scene.background = new THREE.Color(dark ? '#141a36' : '#f1cf90'); s.scene.environmentIntensity = dark ? 0.32 : 0.45; s.sun.intensity = dark ? 2.4 : 3.3;
    this.far.traverse(o => { if (o.userData.pane) o.material.color.set(dark ? '#7f9be8' : '#fffbe8').multiplyScalar(dark ? 1 : 1.6); });
    for (const id of IDS) this.actors[id].theme(PAINT[dark ? 'dark' : 'light'][id]);
  }

  // mode: 'run' follows `lead`; 'team' shows everybody, glad or not
  draw({ w, h, mode, lead, rolled = 0, glad }, now) {
    const dt = this.calm ? 0.05 : clamp(now - this.last, 0, 0.06); this.last = now;
    const who = mode === 'run' ? lead.id : null, moving = mode === 'run' && lead.mood === 'drive', works = mode === 'run' && lead.mood === 'work';
    const gone = who === this.who ? rolled - (this.was ?? rolled) : 0; this.who = who; this.was = rolled;
    this.went = (this.went + clamp(Math.abs(gone), 0, 1.4)) % 1200;
    this.lane.position.x = -(this.went % 1.2); this.far.position.x = -(this.went % 4);
    const spots = { husky1: [-1.35, 0.25, -Math.PI / 2 + 0.35], mir1: [1.35, 0.25, -Math.PI / 2 - 0.35], jackal1: [0, -0.35, -Math.PI / 2] }, turns = this.calm ? 30 : 1;
    for (const id of IDS) {
      const a = this.actors[id], here = mode !== 'run' || id === who; a.group.visible = here; if (!here) continue;
      const [x, y, yaw] = mode === 'run' ? [0.1, -0.1, -0.5] : spots[id];
      for (let i = 0; i < turns; i++) a.act(dt, { at: { x, y, yaw }, see: mode !== 'run' ? [Math.sin(now * 0.4) * 1.2, -5, 1] : works ? [-0.6, -1.6, 0.8] : moving ? [3, -2.2, 0.9] : [0.6, -4, 1], mood: mode !== 'run' ? (glad === true ? 'happy' : glad === false ? 'scared' : 'calm') : MOOD[lead.mood] ?? 'calm', rolled, speed: moving ? 0.3 : 0, calm: this.calm });
      if (moving && !this.calm) a.group.position.z += Math.abs(Math.sin(this.went * 7)) * 0.012;
      const size = id === 'jackal1' ? [0.26, 0.28, 0.22] : SIZE, holding = mode === 'run' && lead.holding, part = this.calm ? 0.45 : 0.3 + 0.26 * (0.5 - 0.5 * Math.cos(now * 1.7));
      a.reach(a.work({ ...(works && !holding ? { kind: 'PICK', part, target: [-1.12, 0.28, 0.665 + 0.16] } : {}), size, holding }));
      if (mode === 'run') { this.box.visible = holding; if (holding) { const hand = a.inHand(size); this.box.position.set(...hand.pos); this.box.rotation.z = hand.yaw; this.box.scale.set(...size.map((v, i) => v / SIZE[i])); } }
    }
    if (mode !== 'run') this.box.visible = false;
    this.shelf.visible = works && !lead.holding; this.shelf.position.set(-1.12, 0.28, 0); this.shelf.rotation.z = -0.5;
    if (w !== this.wide || h !== this.tall) this.fit(w, h, [{ x: 0, y: 0, w, h, round: 0 }]);
    const cam = this.lens, tan = Math.tan(12 * Math.PI / 180), wide = mode === 'run' ? 3.5 : 4.3, far = Math.max(wide / 2 / tan / (w / h), 1.75 / 2 / tan); cam.aspect = w / h; cam.updateProjectionMatrix();
    cam.position.set(0, 1.15, far); cam.lookAt(0, 0.86, 0); this.shoot({ x: 0, y: 0, w, h }, this.set.scene, cam); this.fresh = false;
  }
}
