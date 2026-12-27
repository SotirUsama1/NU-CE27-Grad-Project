// The opening scene. husky1 puts boxes on the belt, mir1 takes them off, and jackal1 has a tower of parcels and too much speed.
import * as THREE from 'three';
import { clamp } from '../world.js';
import { due, rate } from '../rate.js';
import { Actor, ease, soft } from './cast.js';
import { Lens } from './lens.js';
import { BELT, Warehouse } from './set.js';

const BEAT = 10, SIZE = [0.4, 0.46, 0.32], FROM = -1.2, TO = 1.2, H = SIZE[2] / 2, FRONT = -Math.PI / 2;
const SPOT = { stack: [-2.2, 0.75, 0.47 + H], from: [FROM, BELT.y, BELT.top + H], to: [TO, BELT.y, BELT.top + H], pallet: [2.2, 0.75, 0.47 + H] };
const PARCELS = [[0.3, 0.3, 0.16], [0.25, 0.26, 0.13], [0.19, 0.19, 0.12]];
const COLORS = { light: { husky1: '#ff7426', mir1: '#1f7ff0', jackal1: '#00bd95' }, dark: { husky1: '#ff8a35', mir1: '#3f98ff', jackal1: '#1fd3a8' } };
const SAYS = { husky1: 'Big box? Give it here.', mir1: 'Smooth and steady.', jackal1: 'Did someone say zoom?' };

export class Stage {
  constructor(host, { calm = false } = {}) {
    Object.assign(this, { host, calm, t: calm ? 7.4 : 0.4, look: { x: 0, y: 0 }, wish: { x: 0, y: 0 }, seen: 0, scale: 1, slow: 0, count: 0 });
    const r = this.renderer = new THREE.WebGLRenderer({ antialias: false, powerPreference: 'high-performance' });
    r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFShadowMap; r.toneMapping = THREE.NoToneMapping;
    host.append(r.domElement, this.bubble = Object.assign(document.createElement('p'), { className: 'bubble', hidden: true }));
    this.lens = new Lens(r);
    this.scene = new THREE.Scene(); this.scene.fog = new THREE.Fog('#fff', 9, 34);
    this.root = new THREE.Group(); this.root.rotation.x = -Math.PI / 2; this.scene.add(this.root);
    this.camera = new THREE.PerspectiveCamera(27, 1, 0.3, 60);
    this.set = new Warehouse(this.root); this.lights();
    this.actors = Object.fromEntries(['husky1', 'mir1', 'jackal1'].map(id => [id, new Actor(id)]));
    for (const id in this.actors) this.root.add(this.actors[id].group);
    this.boxes = [0, 1, 2].map(() => this.crate(...SIZE)); this.tower = PARCELS.map(p => this.crate(...p));
    for (const s of [SPOT.stack, SPOT.pallet]) { this.set.pallet(s[0], s[1]); this.crate(0.5, 0.56, 0.31).position.set(s[0], s[1], 0.31); }
    this.zoom = { lean: [0, 0], push: [0, 0], x: 0, y: -1.45, speed: 0 };
    this.theme(false); this.size();
    this.watch = new ResizeObserver(() => this.size()); this.watch.observe(host);
    const on = (name, f) => { addEventListener(name, f, { passive: true }); return () => removeEventListener(name, f); };
    this.off = [on('pointermove', e => { this.wish = { x: clamp((e.clientX / innerWidth - 0.5) * 2, -1, 1), y: clamp((e.clientY / innerHeight - 0.5) * 2, -1, 1) }; host.style.cursor = this.hit(e) ? 'pointer' : ''; })];
    host.addEventListener('click', e => { const a = this.hit(e); if (a) this.greet(a); });
    if (calm) for (let i = 0; i < 90; i++) this.play(1 / 30, true);
    this.last = performance.now();
    const ready = due();
    this.frame = now => { if (this.gone) return; if (!ready(now)) { this.wait = requestAnimationFrame(this.frame); return; } const dt = Math.max(0, now - this.last) / 1000; this.last = now; this.pace(dt); this.draw(Math.min(0.05, dt)); if (!calm || this.stirred > 0) this.wait = requestAnimationFrame(this.frame); };
    this.wait = requestAnimationFrame(this.frame);
  }

  crate(l, w, h) { const m = new THREE.Mesh(soft(l, w, h, 0.018, 2), this.set.card); m.castShadow = m.receiveShadow = true; this.root.add(m); return m; }

  lights() {
    const sun = this.sun = new THREE.DirectionalLight('#fff', 3); sun.position.set(3.6, 7.2, 5.2); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048);
    Object.assign(sun.shadow.camera, { left: -6, right: 6, top: 6, bottom: -6, near: 0.5, far: 24 }); sun.shadow.normalBias = 0.025; sun.shadow.radius = 4;
    this.rim = new THREE.DirectionalLight('#fff', 2); this.rim.position.set(-3, 4, -8);
    this.fill = new THREE.HemisphereLight('#fff', '#fff', 1);
    this.scene.add(sun, this.rim, this.fill);
  }

  // what shiny paint reflects: soft windows around and above
  room(dark) {
    const s = new THREE.Scene(), tone = (c, k) => new THREE.MeshBasicMaterial({ color: new THREE.Color(c).multiplyScalar(k) });
    s.background = new THREE.Color(dark ? '#1a2140' : '#8d8478');
    const pane = (x, y, z, w, h, m) => { const p = new THREE.Mesh(new THREE.PlaneGeometry(w, h), m); p.material.side = THREE.DoubleSide; p.position.set(x, y, z); p.lookAt(0, 0, 0); s.add(p); };
    pane(3, 6, 4, 4, 3, tone(dark ? '#ffc27a' : '#fff3da', dark ? 7 : 8)); pane(-6, 3, 3, 2.5, 4, tone(dark ? '#7f9bff' : '#cfe9ff', dark ? 2.4 : 3.2)); pane(0, 2.5, -8, 6, 5, tone(dark ? '#5c7be0' : '#d8efff', dark ? 1.8 : 4)); pane(6, 1.5, 0, 2, 3, tone(dark ? '#ff9f5a' : '#ffd9a0', dark ? 2 : 2.4));
    const floor = new THREE.Mesh(new THREE.CircleGeometry(12, 24).rotateX(-Math.PI / 2), tone(dark ? '#4a4256' : '#b7a78c', 0.8)); floor.position.y = -2; s.add(floor);
    const maker = new THREE.PMREMGenerator(this.renderer), map = maker.fromScene(s, 0.02).texture; maker.dispose();
    this.scene.environment?.dispose(); return map;
  }

  theme(dark) {
    const f = this.lens.film, name = dark ? 'dark' : 'light', haze = dark ? '#1c2549' : '#f3d9ae';
    this.scene.environment = this.room(dark); this.scene.environmentIntensity = dark ? 0.5 : 0.42;
    this.scene.background = new THREE.Color(haze); this.scene.fog.color.set(haze); this.scene.fog.near = dark ? 9 : 13; this.scene.fog.far = dark ? 44 : 62;
    this.sun.color.set(dark ? '#ffcf96' : '#ffe6bd'); this.sun.intensity = dark ? 2.5 : 4.4;
    this.rim.color.set(dark ? '#7c9bff' : '#bfe3ff'); this.rim.intensity = dark ? 3 : 1.8;
    this.fill.color.set(dark ? '#6f86d8' : '#fff4e0'); this.fill.groundColor.set(dark ? '#4c3a3a' : '#c8a878'); this.fill.intensity = dark ? 0.6 : 0.5;
    f.bright.value = dark ? 1.05 : 0.92; f.rich.value = dark ? 1.08 : 1.22; f.spread.value = dark ? 0.075 : 0.045;
    f.tintLow.value.setRGB(...(dark ? [0.9, 0.96, 1.12] : [0.95, 0.99, 1.05])); f.tintHigh.value.setRGB(...(dark ? [1.03, 1, 0.96] : [1.03, 1, 0.95]));
    f.veil.value.set(dark ? '#0f1530' : '#f5c400');
    this.set.theme(dark);
    for (const id in this.actors) this.actors[id].theme(COLORS[name][id]);
    if (this.calm) requestAnimationFrame(() => !this.gone && this.draw(0));
  }

  size() {
    const { clientWidth: w, clientHeight: h } = this.host;
    if (!w || !h || this.gone) return;
    const ratio = Math.min(devicePixelRatio || 1, 1.75, Math.sqrt(3.2e6 / (w * h))) * this.scale;
    this.renderer.setPixelRatio(ratio); this.renderer.setSize(w, h, false);
    const W = this.renderer.domElement.width, T = this.renderer.domElement.height;
    this.lens.size(W, T); this.set.mirror.target.setSize(Math.round(W / 2.5), Math.round(T / 2.5));
    this.camera.aspect = w / h;
    // beside the words on a wide screen, above them on a tall one; always wide enough for all three
    this.beside = !matchMedia('(max-width: 760px), (max-aspect-ratio: 1/1)').matches;
    this.far = Math.max(6.2, (this.beside ? 4.75 : 4.7) / (2 * Math.tan(13.5 * Math.PI / 180) * this.camera.aspect * (this.beside ? 0.6 : 1)));
    this.lens.pass.focus.uniforms.focus.value.set(this.far + 2.6, 9);
    if (this.beside) this.camera.setViewOffset(w, h, -w * 0.2, 0, w, h); else this.camera.clearViewOffset();
    this.lens.film.calm.value.set(this.beside ? 0.96 : 0, 0.55);
    this.camera.updateProjectionMatrix();
    if (this.calm) this.draw(0);
  }

  // a slow computer gets fewer dots, never a jerky picture
  pace(dt) {
    if (this.fps !== rate.fps) { this.fps = rate.fps; this.slow = 1 / rate.fps; this.count = 0; }
    if (++this.count < 40 || this.calm) return;
    this.slow = this.slow * 0.96 + dt * 0.04;
    if (this.slow > 1.29 / rate.fps && this.scale > 0.71) { this.scale *= 0.84; this.slow = 1 / rate.fps; this.count = 0; this.size(); }
  }

  hit(e) {
    const b = this.host.getBoundingClientRect(), ray = this.ray ??= new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2((e.clientX - b.left) / b.width * 2 - 1, 1 - (e.clientY - b.top) / b.height * 2), this.camera);
    return ray.intersectObjects(Object.values(this.actors).map(a => a.group), true)[0]?.object.userData.actor;
  }

  greet(actor) {
    actor.cheer = 1.6; this.bubble.hidden = false; this.bubble.replaceChildren(Object.assign(document.createElement('b'), { textContent: actor.id }), SAYS[actor.id]);
    this.talks = { actor, until: this.t + 3 };
    if (this.calm) { actor.cheer = 0; this.draw(0); clearTimeout(this.hush); this.hush = setTimeout(() => { this.bubble.hidden = true; }, 3000); }
  }

  // box n, s seconds after husky1 starts to put it down: where it lies, or who holds it
  box(s) {
    if (s < -3.8) return { pos: SPOT.stack, grow: ease((s + 7) / 0.6) };
    if (s < 2.4) return { by: 'husky1', from: SPOT.stack, to: SPOT.from };
    if (s < 8.2) return { pos: [FROM + (TO - FROM) * ease((s - 2.8) / 3.2), BELT.y, SPOT.from[2]], grow: 1 };
    if (s < 12.4) return { by: 'mir1', from: SPOT.to, to: SPOT.pallet };
    return { pos: SPOT.pallet, grow: 1 - ease((s - 13) / 0.5) };
  }

  // jackal1: looks at the viewer, turns, races once around, stops hard, saves its tower
  race(t) {
    const s = t % 16, go = clamp((s - 7.2) / 4.2, 0, 1), a = ease(go) * Math.PI * 2, rx = 1.35, ry = 0.36, cy = -1.72;
    const x = 0.1 + Math.sin(a) * rx, y = cy - ry + (1 - Math.cos(a)) * ry, along = Math.atan2(Math.sin(a) * ry, Math.cos(a) * rx);
    if (s < 6.4) return { x: 0.1, y: cy - ry, yaw: FRONT + this.look.x * 0.4, s };
    if (s < 7.2) return { x: 0.1, y: cy - ry, yaw: FRONT + ease((s - 6.4) / 0.8) * Math.PI / 2, s };
    if (s < 11.4) return { x, y, yaw: along < -0.01 ? along + Math.PI * 2 : along, s };
    return { x: 0.1, y: cy - ry, yaw: ease((s - 11.4) / 0.9) * FRONT + (s > 12.3 ? this.look.x * 0.4 * ease((s - 12.3) / 0.8) : 0), s };
  }

  play(dt, still = false) {
    if (!still) this.t += dt;
    const t = this.t, s = t % BEAT, A = this.actors, f = 1 - Math.exp(-dt * 5), eye = [this.look.x * 3.4, -5, 1.5 - this.look.y * 1.1];
    this.look.x += (this.wish.x - this.look.x) * f; this.look.y += (this.wish.y - this.look.y) * f;
    const n = Math.floor(t / BEAT), glide = ease((s - 2.8) / 3.2), rides = [FROM + (TO - FROM) * glide, BELT.y - 0.4, 0.8];
    const jobs = {
      husky1: s < 4 ? { kind: 'PLACE', part: s / 4, target: SPOT.from } : s < 8 ? { kind: 'PICK', part: (s - 4) / 4, target: SPOT.stack } : {},
      mir1: s < 4 ? { kind: 'PLACE', part: s / 4, target: SPOT.pallet } : s >= 6 ? { kind: 'PICK', part: (s - 6) / 4, target: SPOT.to } : {},
    };
    const holds = { husky1: s < 2.4 || s > 6.2, mir1: s < 2.4 || s > 8.2 };
    // who looks where
    const j = this.race(t), z = this.zoom, moved = Math.hypot(j.x - z.x, j.y - z.y), speed = dt ? clamp(moved / dt, 0, 3.2) : 0, racing = j.s > 7.2 && j.s < 11.4, rescue = j.s > 10.9 && j.s < 13;
    const jack = [j.x, j.y, 0.7], see = {
      husky1: s > 0.8 && s < 2.8 ? [FROM - 0.3, -0.7, 0.75] : s > 4 && s < 6.4 ? [-2.7, -0.5, 0.7] : racing || rescue ? jack : s < 4 ? rides : eye,
      mir1: s < 2.6 ? [2.7, -0.5, 0.7] : s < 6 ? (racing ? jack : [rides[0], -0.6, 0.9]) : s < 8.6 ? [TO - 0.3, -0.7, 0.75] : racing || rescue ? jack : eye,
      jackal1: racing ? [j.x + Math.cos(j.yaw) * 2, j.y + Math.sin(j.yaw) * 2, 0.55] : rescue ? [j.x + Math.cos(j.yaw), j.y + Math.sin(j.yaw), 1.4] : eye,
    };
    const mood = { husky1: s > 4 && s < 6.6 || s > 0.6 && s < 2.4 ? 'busy' : s > 2.7 && s < 4 ? 'happy' : 'calm', mir1: s > 6.2 && s < 8.4 || s < 2.4 ? 'busy' : s > 2.7 && s < 4.6 ? 'happy' : 'calm', jackal1: rescue && j.s < 12.4 ? 'scared' : racing || j.s > 12.4 && j.s < 14.6 ? 'happy' : 'calm' };
    const spot = { husky1: { x: -1.2, y: 0.12, yaw: FRONT + 0.2 }, mir1: { x: 1.25, y: 0.12, yaw: FRONT - 0.2 }, jackal1: j };
    z.rolled = (z.rolled ?? 0) + moved;
    for (const id in A) {
      A[id].act(dt, { at: spot[id], see: see[id], mood: mood[id], calm: this.calm, rolled: id === 'jackal1' ? z.rolled : 0, speed: id === 'jackal1' ? clamp((speed - z.speed) / (dt || 1) * 0.12, -1, 1) : 0 });
      if (jobs[id]) A[id].reach(A[id].work({ ...jobs[id], size: SIZE, holding: holds[id] }));
    }

    // the tower leans against every push
    const c = Math.cos(j.yaw), k = Math.sin(j.yaw), vx = dt ? (j.x - z.x) / dt : 0, vy = dt ? (j.y - z.y) / dt : 0, acc = [vx - (z.vx ?? 0), vy - (z.vy ?? 0)].map(v => dt ? clamp(v / dt, -9, 9) : 0);
    const pull = [-(acc[0] * c + acc[1] * k), -(-acc[0] * k + acc[1] * c)];
    for (const i of [0, 1]) { z.push[i] += ((pull[i] * 0.032 + (this.calm ? 0 : Math.sin(t * (1.7 + i)) * 0.012) - z.lean[i]) * 95 - z.push[i] * 5) * dt; z.lean[i] = clamp(z.lean[i] + z.push[i] * dt, -0.34, 0.34); }
    Object.assign(z, { x: j.x, y: j.y, vx, vy, speed });
    let up = A.jackal1.look.deck + 0.02 + A.jackal1.lift, ox = -0.06, oy = 0;
    this.tower.forEach((m, i) => {
      const [, , h] = PARCELS[i], l = 0.55 + i * 0.45; ox += z.lean[0] * h * l; oy += z.lean[1] * h * l;
      m.position.set(j.x + ox * c - oy * k, j.y + ox * k + oy * c, up + h / 2); m.rotation.set(0, 0, j.yaw + (i - 1) * 0.16); m.rotateY(z.lean[0] * l); m.rotateX(-z.lean[1] * l); up += h;
    });
    const J = A.jackal1, tx = ox - J.look.base, wave = J.cheer > 0 ? Math.sin(J.cheer * 11) * 0.35 : 0, high = up - J.look.deck - J.lift + 0.02;
    J.reach(J.cheer > 0 ? [0.5 + wave, 0.3, 0.85, 1.1] : [Math.atan2(oy, tx), Math.hypot(tx, oy), high + (racing ? 0.05 : 0), FRONT]);

    this.boxes.forEach((mesh, i) => {
      const b = this.box(t - (n - 1 + i) * BEAT);
      if (b.by) {
        const a = A[b.by], hand = a.inHand(SIZE), target = jobs[b.by].target ?? b.to;
        mesh.position.set(...hand.pos.map((v, q) => v + (target[q] - v) * Math.min(1, a.lock * 1.6))); mesh.rotation.z = hand.yaw - Math.PI / 2; mesh.scale.setScalar(1);
      } else { mesh.position.set(...b.pos); mesh.rotation.z = 0; mesh.scale.setScalar(Math.max(0.001, b.grow)); }
    });
    if (!this.calm) this.set.rib.offset.x = -((n + glide) * (TO - FROM) / 0.2 % 1);
  }

  draw(dt) {
    this.play(dt);
    // the camera comes down from the roof, then follows the pointer a little
    this.seen += dt;
    const come = this.calm ? 1 : 1 - (1 - clamp(this.seen / 2.6, 0, 1)) ** 3, tall = !this.beside, k = this.camera;
    this.lens.film.open.value = this.calm ? 1 : ease(this.seen / 0.7);
    k.position.set(this.look.x * 0.45 + (1 - come) * 1.6, 1.5 - this.look.y * 0.16 + (tall ? 0.3 : 0) + (1 - come) * 1.9, this.far + (1 - come) * 2.4 + 0.4);
    k.lookAt(this.look.x * 0.1, (tall ? 0.95 : 0.98) + (1 - come) * 0.5, 0); k.updateMatrixWorld();
    this.set.drift(this.t);
    this.renderer.shadowMap.needsUpdate = true;
    if (this.calm || this.count % 2 || this.seen < 0.1) this.set.mirror.shoot(this.renderer, this.scene, k, [this.set.ground, this.set.dust, ...this.set.lines, ...this.set.shafts]);
    this.lens.shoot(this.scene, k);
    if (this.talks) {
      const { actor, until } = this.talks;
      if (this.t > until && !this.calm) { this.talks = null; this.bubble.hidden = true; }
      else { const p = actor.head.getWorldPosition(new THREE.Vector3()); p.y += 0.42; p.project(k); this.bubble.style.transform = `translate(${((p.x + 1) / 2 * this.host.clientWidth).toFixed(1)}px, ${((1 - p.y) / 2 * this.host.clientHeight).toFixed(1)}px) translate(-50%, -100%)`; }
    }
  }

  close() {
    this.gone = true; cancelAnimationFrame(this.wait); clearTimeout(this.hush); this.watch.disconnect(); this.off.forEach(f => f());
    this.scene.traverse(o => { o.geometry?.dispose(); }); this.lens.close(); this.set.mirror.target.dispose();
    this.renderer.dispose(); this.renderer.forceContextLoss(); this.host.replaceChildren(); this.host.style.cursor = '';
  }
}
