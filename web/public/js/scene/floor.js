// The moving picture of the warehouse. floor.draw(timeline, t) shows second t of a run.
import * as THREE from 'three';
import { OrbitControls } from '../../vendor/three/OrbitControls.js';
import { clamp } from '../world.js';
import { Building, TONES } from './building.js';
import { Ribbon } from './paths.js';
import { COLORS, Robot } from './robots.js';
import { mat, slab } from './shapes.js';

const LAMPS = { light: { wait: '#f2b200', bad: '#d93636', off: '#8b9197' }, dark: { wait: '#e0a800', bad: '#e5534b', off: '#5b6167' } };
const VIEWS = { flat: { fov: 9, tilt: 0.0001 }, solid: { fov: 28, tilt: 0.66 }, follow: { fov: 34, tilt: 0.5 } };
const V = new THREE.Vector3();

export const hasWebGL = () => {
  try { return !!document.createElement('canvas').getContext('webgl2'); } catch { return false; }
};

export class Floor {
  constructor(host, world, { calm = false } = {}) {
    Object.assign(this, { host, world, calm });
    const renderer = this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.domElement.setAttribute('aria-hidden', 'true');
    host.prepend(renderer.domElement);
    this.labels = document.createElement('div');
    this.labels.className = 'tags';
    this.labels.setAttribute('aria-hidden', 'true');
    host.append(this.labels);

    this.scene = new THREE.Scene();
    this.root = new THREE.Group();
    this.root.rotation.x = -Math.PI / 2; // the map has z up, three.js has y up
    this.scene.add(this.root);
    this.sky = new THREE.HemisphereLight('#ffffff', '#b9bdc0', 1.7);
    this.sun = new THREE.DirectionalLight('#fff6e8', 2);
    this.sun.position.set(-3, 48, 2);
    this.sun.target.position.set(10, 0, -12);
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.set(2048, 2048);
    Object.assign(this.sun.shadow.camera, { left: -29, right: 29, top: 29, bottom: -29, near: 5, far: 90 });
    this.sun.shadow.bias = -0.0006; this.sun.shadow.normalBias = 0.03;
    this.scene.add(this.sky, this.sun, this.sun.target);

    this.camera = new THREE.PerspectiveCamera(VIEWS.flat.fov, 1, 1, 900);
    this.controls = new OrbitControls(this.camera, renderer.domElement);
    Object.assign(this.controls, { enableDamping: !calm, dampingFactor: 0.12, maxPolarAngle: 1.45, zoomSpeed: 0.9, screenSpacePanning: false });
    this.controls.addEventListener('start', () => { this.fly = null; this.free = true; this.onfree?.(); });
    this.controls.addEventListener('change', () => { this.dirty = true; });

    this.building = new Building(world);
    this.root.add(this.building.group);
    this.robots = {}; this.ahead = {}; this.behind = {}; this.tags = {};
    for (const id of world.robotIds) {
      const robot = this.robots[id] = new Robot(id, world.robots[id].type);
      this.ahead[id] = new Ribbon({ flow: true });
      this.behind[id] = new Ribbon();
      this.root.add(robot.group, this.behind[id].mesh, this.ahead[id].mesh);
      this.tags[id] = this.tag('robot', id, id);
    }
    this.boxes = {}; this.goals = {}; this.blocks = [];
    this.view = 'flat';
    this.theme(false);
    this.size();
    this.look('flat', { now: true });
    new ResizeObserver(() => this.size()).observe(host);
  }

  tag(kind, text, id) {
    const e = document.createElement('div');
    e.className = `tag ${kind}`;
    if (id) e.dataset.robot = id;
    e.textContent = text;
    this.labels.append(e);
    return e;
  }

  size() {
    const { clientWidth: w, clientHeight: h } = this.host;
    if (!w || !h) return;
    this.w = w; this.h = h;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.75));
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    if (!this.free) this.look(this.view, { now: true });
    this.dirty = true;
  }

  theme(dark) {
    const name = dark ? 'dark' : 'light', tones = TONES[name];
    this.scene.background = new THREE.Color(tones.yard);
    this.sun.intensity = tones.sun; this.sky.intensity = tones.fill;
    this.building.theme(tones);
    for (const id in this.robots) {
      this.robots[id].theme(COLORS[name][id], LAMPS[name]);
      this.ahead[id].color(COLORS[name][id]); this.behind[id].color(COLORS[name][id]);
    }
    this.dirty = true;
  }

  // ---- a new run: its boxes get their own meshes and names

  open(timeline) {
    for (const id in this.boxes) { this.root.remove(this.boxes[id].mesh); this.boxes[id].tag.remove(); }
    for (const id in this.goals) this.goals[id].remove();
    for (const b of this.blocks) this.root.remove(b.mesh);
    this.boxes = {}; this.goals = {}; this.blocks = [];
    this.timeline = timeline;
    this.building.without(timeline?.boxes ?? []);
    for (const id of timeline?.boxes ?? []) {
      const { size, label } = this.world.boxes[id];
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), new THREE.MeshLambertMaterial({ map: this.building.cardboard, color: '#e8b873' }));
      mesh.castShadow = mesh.receiveShadow = true;
      this.root.add(mesh);
      this.boxes[id] = { mesh, tag: this.tag('box', label) };
    }
    for (const b of timeline?.run.blocks ?? []) this.blocks.push({ ...b, mesh: this.barrier(b.size) });
    this.where = this.extent();
    this.free = false;
    this.dirty = true;
  }

  // a live run grew: same run, maybe new boxes
  refresh(timeline) {
    if (timeline.boxes.some(id => !this.boxes[id]) || timeline.run.blocks.length !== this.blocks.length) {
      const { eye, free } = this;
      this.open(timeline);
      Object.assign(this, { eye, free });
      if (!free) this.look(this.view);
    } else this.timeline = timeline;
    this.dirty = true;
  }

  measureTags() { for (const e of this.labels.children) { e.wide = 0; e.high = 0; } this.dirty = true; }

  barrier(size) {
    const g = new THREE.Group(), red = mat('#c8372d'), white = mat('#f2f2ee');
    const base = new THREE.Mesh(slab(size, size, 0.5, 0.06, 0.03), mat('#a9865a'));
    g.add(base);
    for (let i = 0; i < 6; i++) {
      const s = new THREE.Mesh(new THREE.BoxGeometry(size / 6, size + 0.04, 0.24), i % 2 ? white : red);
      s.position.set((i - 2.5) * size / 6, 0, 0.42);
      g.add(s);
    }
    g.traverse(o => { if (o.isMesh) o.castShadow = o.receiveShadow = true; });
    this.root.add(g);
    return g;
  }

  // the part of the floor this run uses
  extent() {
    const b = { x0: Infinity, x1: -Infinity, y0: Infinity, y1: -Infinity };
    const see = (x, y, m = 1.6) => { b.x0 = Math.min(b.x0, x - m); b.x1 = Math.max(b.x1, x + m); b.y0 = Math.min(b.y0, y - m); b.y1 = Math.max(b.y1, y + m); };
    const tl = this.timeline;
    if (!tl?.cards.length) return { x0: -12, x1: 32.4, y0: -11.6, y1: 38 };
    for (const id in tl.run.tracks) if (!tl.live || tl.cards.some(c => c.robot === id)) for (const p of tl.run.tracks[id]) see(p[1], p[2]);
    for (const c of tl.cards) {
      const s = c.node && this.world.stand(c.node);
      if (s) see(s[0], s[1], 2);
      if (c.node === 'dock') see(-1.34, 33, 2.4);
    }
    if (b.x0 === Infinity) return { x0: -12, x1: 32.4, y0: -11.6, y1: 38 };
    const more = Math.max(0, 14 - (b.x1 - b.x0)) / 2, tall = Math.max(0, 14 - (b.y1 - b.y0)) / 2;
    return { x0: b.x0 - more, x1: b.x1 + more, y0: b.y0 - tall, y1: b.y1 + tall };
  }

  // ---- camera

  look(view, { now = false, robot = null } = {}) {
    this.view = view;
    if (robot) this.followed = robot;
    this.free = false;
    this.where ??= this.extent();
    const { fov, tilt } = VIEWS[view], { x0, x1, y0, y1 } = this.where, half = Math.tan(fov * Math.PI / 360);
    const bar = Math.min(0.2, 56 / (this.h || 600)); // the buttons lie over the top of the picture
    let target = [(x0 + x1) / 2, (y0 + y1) / 2], far;
    if (view === 'flat') far = Math.max((y1 - y0) / 2 / (1 - bar), (x1 - x0) / 2 / this.camera.aspect) / half * 1.03 + 2;
    else if (view === 'solid') far = Math.max((y1 - y0) * 0.41 / (1 - bar), (x1 - x0) / 2 / this.camera.aspect) / half * 1.1 + 4;
    else { const g = this.robots[this.followed ?? 'husky1'].group.position; target = [g.x, g.y]; far = 8.5; }
    if (view === 'flat') {
      // room to spare goes to the building, not to the yard
      const [w, h] = [far * half * this.camera.aspect, far * half], slide = (c, r, a, b) => (2 * r > b - a ? (a + b) / 2 : clamp(c, a + r, b - r));
      target = [slide(target[0], w, -12.6, 33), slide(target[1] + h * bar, h, -12.4, 38.4 + 2 * h * bar)];
      const { x0: l, x1: r, y0: d, y1: u } = this.where;
      target = [clamp(target[0], r - w, l + w), clamp(target[1], u - h * (1 - 2 * bar), d + h)];
    }
    const turn = view === 'flat' ? 0 : view === 'solid' ? -0.42 : -0.6;
    const goal = { fov, far, tilt, turn, x: target[0], y: target[1] };
    if (now || this.calm || !this.eye) { this.eye = goal; this.fly = null; this.aim(); }
    else {
      // start from what is on screen now, also when it was turned by hand
      const t = this.controls.target, c = this.camera.position.clone().sub(t), s = new THREE.Spherical().setFromVector3(c);
      this.fly = { from: { fov: this.camera.fov, far: s.radius, tilt: s.phi, turn: s.theta, x: t.x, y: -t.z }, to: goal, at: performance.now(), ms: 900 };
    }
    this.dirty = true;
  }

  aim() {
    const e = this.eye, c = this.camera;
    c.fov = e.fov; c.near = Math.max(0.5, e.far * 0.05); c.far = e.far * 3 + 120;
    this.controls.target.set(e.x, 0, -e.y);
    c.position.setFromSphericalCoords(e.far, Math.max(e.tilt, 0.0001), e.turn).add(this.controls.target);
    this.controls.enableRotate = this.view !== 'flat';
    this.controls.mouseButtons.LEFT = this.view === 'flat' ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
    this.controls.touches.ONE = this.view === 'flat' ? THREE.TOUCH.PAN : THREE.TOUCH.ROTATE;
    c.updateProjectionMatrix();
    c.lookAt(this.controls.target);
  }

  zoom(by) {
    this.fly = null; this.free = true;
    const t = this.controls.target;
    this.camera.position.sub(t).multiplyScalar(by).add(t);
    this.dirty = true;
  }

  cameraStep() {
    if (this.fly) {
      const { from, to, at, ms } = this.fly, f = clamp((performance.now() - at) / ms, 0, 1), e = f < 0.5 ? 4 * f ** 3 : 1 - (-2 * f + 2) ** 3 / 2;
      const mix = k => from[k] + (to[k] - from[k]) * e;
      const fov = mix('fov'), wide = (d, v) => Math.log(d * Math.tan(v * Math.PI / 360));
      // keep the picture the same size while the lens changes
      const far = Math.exp(wide(from.far, from.fov) + (wide(to.far, to.fov) - wide(from.far, from.fov)) * e) / Math.tan(fov * Math.PI / 360);
      this.eye = { fov, far, tilt: mix('tilt'), turn: mix('turn'), x: mix('x'), y: mix('y') };
      if (f === 1) this.fly = null;
      this.aim();
      return true;
    }
    if (this.view === 'follow') {
      const g = this.robots[this.followed ?? 'husky1'].group.position, t = this.controls.target;
      const dx = g.x - t.x, dz = -g.y - t.z;
      if (Math.hypot(dx, dz) > 1e-4) { t.x += dx; t.z += dz; this.camera.position.x += dx; this.camera.position.z += dz; this.dirty = true; }
    }
    return this.controls.update();
  }

  // pixels per metre at the point looked at
  get sharpness() {
    return this.h / (2 * Math.tan(this.camera.fov * Math.PI / 360) * this.camera.position.distanceTo(this.controls.target));
  }

  // ---- one picture

  draw(t, { now = performance.now() / 1000, playing = false } = {}) {
    const moving = this.cameraStep();
    if (!playing && !moving && !this.dirty && t === this.drawn) return false;
    this.dirty = false; this.drawn = t;
    const tl = this.timeline, px = this.sharpness, calm = this.calm;
    // far away, robots and mission boxes are drawn larger than life so they can be seen
    const scale = clamp(27 / px, 1, 1.75), boxScale = clamp(21 / px, 1, 1.6);
    const states = tl ? this.world.robotIds.map(id => tl.robotAt(id, t)) : this.world.robotIds.map(id => ({ id, x: this.world.robots[id].home[0], y: this.world.robots[id].home[1], yaw: -Math.PI / 2, mood: 'idle' }));
    this.building.move(calm ? 0 : t);
    const boxes = {};
    for (const id in this.boxes) boxes[id] = tl.boxAt(id, t);

    for (const r of states) {
      const robot = this.robots[r.id];
      robot.show(r, this.job(r, tl, t), { scale, rolled: tl ? tl.metres(r.id, t) : 0, now, calm });
      robot.glow(r.mood);
      const way = tl?.route(r.id, t), wide = clamp(7 / px, 0.16, 0.42);
      this.ahead[r.id].set(way?.points, wide);
      if (!calm) this.ahead[r.id].flow(now);
      this.behind[r.id].set(tl && r.moving ? tl.trail(r.id, t) : null, wide * 0.7, { z: 0.02, fade: true });
      this.pin(this.tags[r.id], [r.x, r.y, 0.9 * scale], 'up', { ...r, big: 0.55 * scale * px });
    }

    for (const id in boxes) {
      const { mesh, tag } = this.boxes[id], b = boxes[id], size = this.world.boxes[id].size;
      if (b.state === 'held') {
        const r = states.find(s => s.id === b.robot), hand = this.robots[b.robot].inHand(r, size.map(v => v * boxScale), scale), lock = this.robots[b.robot].lock;
        const job = this.job(r, tl, t);
        if (lock && job.target) { const e = Math.min(1, lock * 1.6); hand.pos = hand.pos.map((v, i) => v + (job.target[i] - v) * e); }
        mesh.position.set(...hand.pos); mesh.rotation.z = hand.yaw;
        tag.hidden = true;
      } else {
        mesh.position.set(...b.pos); mesh.rotation.z = b.yaw;
        tag.hidden = b.state === 'truck' && px < 24;
        this.pin(tag, b.pos, 'side', { down: b.state !== 'home' });
      }
      mesh.scale.setScalar(boxScale);
      // from straight above, a box on a low shelf is hidden by the shelves over it: draw it through them
      const through = this.view === 'flat' && b.state === 'home';
      if (mesh.material.depthTest === through) { mesh.material.depthTest = !through; mesh.renderOrder = through ? 5 : 0; mesh.material.transparent = through; mesh.material.needsUpdate = true; }
    }
    for (const b of this.blocks) {
      const f = clamp((t - b.t) / 0.7, 0, 1);
      b.mesh.visible = t >= b.t;
      b.mesh.position.set(b.x, b.y, calm ? 0 : (1 - f) ** 2 * 3);
    }
    this.spread();
    this.renderer.render(this.scene, this.camera);
    return true;
  }

  // what the arm is doing for robot state r
  job(r, tl, t) {
    const c = r.card;
    if (!c || r.stage !== 'work') return {};
    const part = r.part ?? Math.min(c.kind === 'INSPECT' ? 0.9 : 0.4, (t - c.work) / 60);
    if (c.kind === 'INSPECT') return { kind: 'INSPECT', part };
    if (c.kind === 'REPORT' || !c.box) return {};
    const size = this.world.boxes[c.box].size;
    if (c.kind === 'PICK') {
      const at = tl.boxAt(c.box, Math.min(t, (tl.trips[c.box]?.find(x => x.pick === c)?.from ?? t + 1) - 0.01));
      return at.pos ? { kind: 'PICK', part, target: at.pos, size, top: at.state === 'down' && !this.world.isBox(at.on?.replace(/^slot:/, '') ?? '') } : {};
    }
    const trip = tl.trips[c.box]?.find(x => x.put === c);
    return trip ? { kind: 'PLACE', part, target: trip.spot, size, top: !this.world.isBox(c.node.replace(/^slot:/, '')) } : {};
  }

  // ---- names over the picture

  pin(tag, [x, y, z], side, info) {
    V.set(x, z, -y).project(this.camera);
    tag.at = { x: (V.x + 1) / 2 * this.w, y: (1 - V.y) / 2 * this.h, side, big: info.big ?? 10 };
    tag.hidden = tag.hidden && side === 'side' ? true : Math.abs(V.x) > 1.02 || Math.abs(V.y) > 1.02 || V.z > 1;
    if (side === 'up') {
      if (tag.dataset.mood !== info.mood) tag.dataset.mood = info.mood;
      const text = info.holding ? `${info.id} · ${this.world.label(info.holding)}` : info.id;
      if (tag.textContent !== text) { tag.textContent = text; tag.wide = 0; }
    } else tag.classList.toggle('down', !!info.down);
  }

  // robots' names win; a box name that would sit on another name moves to a free side or hides
  spread() {
    const taken = [], hit = b => taken.some(o => b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1]);
    const all = [...Object.values(this.tags), ...Object.values(this.boxes).map(b => b.tag)];
    for (const tag of all) {
      if (tag.hidden) { tag.style.visibility = 'hidden'; continue; }
      tag.wide ||= tag.offsetWidth; tag.high ||= tag.offsetHeight;
      const { x, y, side, big } = tag.at, w = tag.wide, h = tag.high, gap = big + 6;
      const spots = side === 'up' ? [[x - w / 2, y - gap - h], [x - w / 2, y + gap], [x + gap, y - h / 2], [x - gap - w, y - h / 2]] : [[x + gap, y - h / 2], [x - gap - w, y - h / 2], [x - w / 2, y - gap - h], [x - w / 2, y + gap]];
      const fits = spots.map(([l, t]) => [clamp(l, 4, this.w - w - 4), clamp(t, 4, this.h - h - 4)]).map(([l, t]) => [l, t, l + w, t + h]);
      const box = fits.find(b => !hit(b)) ?? (side === 'up' ? fits[0] : null);
      tag.style.visibility = box ? '' : 'hidden';
      if (!box) continue;
      taken.push(box);
      tag.style.transform = `translate(${box[0].toFixed(1)}px, ${box[1].toFixed(1)}px)`;
    }
  }
}
