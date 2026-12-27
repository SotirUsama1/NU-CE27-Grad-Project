// The film set of the opening screen: a cartoon warehouse at sunrise (light) or at night (dark).
// x to the right, y away from the camera, z up. Only for looks: the real warehouse is on the map.
import * as THREE from 'three';
import { drawn, slab } from '../scene/shapes.js';
import { carton, soft } from './cast.js';

export const BELT = { y: 1.12, top: 0.6, half: 1.95 };
const DOOR = { x: 0.35, w: 4.4, h: 4.3, y: 13 };

// always the same "random" numbers
function dice(seed = 7) { return () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }; }

const sky = night => drawn(1024, 768, (g, w, h) => {
  const roll = dice(11), a = g.createLinearGradient(0, 0, 0, h * 0.8);
  for (const [f, c] of night ? [[0, '#0b1740'], [0.55, '#2b3f86'], [1, '#7c6bb0']] : [[0, '#4aa7e8'], [0.5, '#a5dcf5'], [1, '#ffe6b0']]) a.addColorStop(f, c);
  g.fillStyle = a; g.fillRect(0, 0, w, h);
  if (night) {
    for (let i = 0; i < 130; i++) { g.fillStyle = `rgba(255,255,255,${0.3 + roll() * 0.7})`; g.beginPath(); g.arc(roll() * w, roll() * h * 0.5, 0.8 + roll() * 1.8, 0, 7); g.fill(); }
    g.fillStyle = '#fff3cf'; g.beginPath(); g.arc(w * 0.66, h * 0.24, 50, 0, 7); g.fill(); g.fillStyle = 'rgba(214,190,140,.45)'; for (const [x, y, r] of [[0.645, 0.22, 10], [0.68, 0.27, 7], [0.67, 0.2, 5]]) { g.beginPath(); g.arc(w * x, h * y, r, 0, 7); g.fill(); }
  } else { g.fillStyle = '#fff6d6'; g.beginPath(); g.arc(w * 0.66, h * 0.36, 56, 0, 7); g.fill(); }
  const puff = (x, y, s, c) => { g.fillStyle = c; for (const [dx, dy, r] of [[-1.5, 0.1, 0.55], [-0.75, -0.25, 0.8], [0.15, -0.5, 1], [1, -0.15, 0.75], [1.65, 0.12, 0.5]]) { g.beginPath(); g.arc(x + dx * s, y + dy * s, r * s, 0, 7); g.fill(); } g.fillRect(x - 1.55 * s, y, 3.2 * s, 0.62 * s); };
  for (const [x, y, s] of [[0.2, 0.2, 40], [0.47, 0.12, 28], [0.86, 0.17, 36], [0.36, 0.4, 24]]) { puff(w * x, h * y + s * 0.2, s, night ? '#3b4c92' : '#d9eefa'); puff(w * x, h * y, s, night ? '#5363a8' : '#ffffff'); }
  const hill = (base, high, c, f, s) => { g.fillStyle = c; g.beginPath(); g.moveTo(0, h); for (let x = 0; x <= w; x += 8) g.lineTo(x, base - Math.sin(x / w * f + s) * high - Math.sin(x / w * f * 2.3 + s * 2) * high * 0.35); g.lineTo(w, h); g.fill(); };
  hill(h * 0.68, 46, night ? '#33407f' : '#9bcfd0', 7, 1);
  for (let i = 0; i < 26; i++) { const x = i / 26 * w + roll() * 14, bw = 22 + roll() * 26, bh = 36 + roll() * 115; g.fillStyle = night ? '#1b2554' : ['#f0c39a', '#eab08d', '#f7d8ae'][i % 3]; g.fillRect(x, h * 0.76 - bh, bw, bh + 50); g.fillStyle = night ? '#ffd873' : '#ffffffaa'; for (let k = 0; k < bh / 13; k++) for (let j = 0; j < 3; j++) if (roll() > 0.45) g.fillRect(x + 4 + j * bw / 3.4, h * 0.76 - bh + 6 + k * 13, 4, 6); }
  hill(h * 0.8, 24, night ? '#1a3550' : '#79bf77', 5, 2.4); hill(h * 0.9, 18, night ? '#12273f' : '#57a565', 6, 0.4);
});

const concrete = () => drawn(1024, 1024, (g, w, h) => {
  const roll = dice(5);
  g.fillStyle = '#b9b4a9'; g.fillRect(0, 0, w, h);
  for (let i = 0; i < 260; i++) { const x = roll() * w, y = roll() * h, r = 30 + roll() * 120, a = g.createRadialGradient(x, y, 0, x, y, r), c = roll() > 0.5 ? '255,248,232' : '70,62,54'; a.addColorStop(0, `rgba(${c},.06)`); a.addColorStop(1, `rgba(${c},0)`); g.fillStyle = a; g.fillRect(x - r, y - r, r * 2, r * 2); }
  for (let i = 0; i < 5000; i++) { g.fillStyle = `rgba(${roll() > 0.5 ? '255,255,255' : '50,44,38'},.09)`; g.fillRect(roll() * w, roll() * h, 1.6, 1.6); }
  g.strokeStyle = 'rgba(60,54,48,.5)'; g.lineWidth = 4; g.strokeRect(0, 0, w, h);
}, { repeat: true });

// a floor that mirrors the scene softly, the more the flatter one looks at it
class Mirror {
  constructor(material) {
    this.target = new THREE.WebGLRenderTarget(2, 2, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter });
    this.camera = new THREE.PerspectiveCamera(); this.matrix = new THREE.Matrix4(); this.amount = { value: 0.5 };
    material.onBeforeCompile = s => {
      s.uniforms.mirrorMap = { value: this.target.texture }; s.uniforms.mirrorAt = { value: this.matrix }; s.uniforms.mirrorAmount = this.amount;
      s.vertexShader = s.vertexShader.replace('#include <common>', '#include <common>\nuniform mat4 mirrorAt; varying vec4 vMirror; varying vec3 vSpot;').replace('#include <project_vertex>', '#include <project_vertex>\nvSpot = (modelMatrix * vec4(transformed, 1.)).xyz; vMirror = mirrorAt * vec4(vSpot, 1.);');
      s.fragmentShader = s.fragmentShader.replace('#include <common>', '#include <common>\nuniform sampler2D mirrorMap; uniform float mirrorAmount; varying vec4 vMirror; varying vec3 vSpot;')
        .replace('#include <opaque_fragment>', `vec2 mu = vMirror.xy / vMirror.w; vec3 mc = vec3(0.);
          for (int i = 0; i < 6; i++) { float a = float(i) * 1.0472; mc += min(textureLod(mirrorMap, mu + vec2(cos(a), sin(a) * 1.7) * .0055, 2.2).rgb, vec3(4.)); }
          float slope = 1. - abs(dot(normalize(cameraPosition - vSpot), vec3(0., 1., 0.)));
          outgoingLight = mix(outgoingLight, mc / 6., mirrorAmount * (.12 + .88 * pow(slope, 3.)) * (.75 + .25 * diffuseColor.r));
          #include <opaque_fragment>`);
    };
  }

  shoot(renderer, scene, camera, hide) {
    const c = this.camera, up = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion), to = new THREE.Vector3(0, 0, -1).applyQuaternion(camera.quaternion).add(camera.position);
    c.position.copy(camera.position); c.position.y *= -1; to.y *= -1; c.up.set(up.x, -up.y, up.z); c.lookAt(to);
    c.projectionMatrix.copy(camera.projectionMatrix); c.projectionMatrix.elements[8] *= -1; c.projectionMatrixInverse.copy(c.projectionMatrix).invert(); c.updateMatrixWorld();
    this.matrix.set(0.5, 0, 0, 0.5, 0, 0.5, 0, 0.5, 0, 0, 0.5, 0.5, 0, 0, 0, 1).multiply(c.projectionMatrix).multiply(c.matrixWorldInverse);
    const auto = renderer.shadowMap.autoUpdate; renderer.shadowMap.autoUpdate = false;
    for (const o of hide) o.visible = false;
    renderer.setRenderTarget(this.target); renderer.render(scene, c);
    for (const o of hide) o.visible = true;
    renderer.shadowMap.autoUpdate = auto;
  }
}

export class Warehouse {
  constructor(root) {
    this.root = root;
    const std = (color, roughness = 0.7, more) => new THREE.MeshStandardMaterial({ color, roughness, ...more });
    this.paint = { wall: std('#e9dcc3', 0.9), band: std('#2c7f86', 0.8), blue: std('#2b5fa8', 0.5), beam: std('#f0862c', 0.5), ink: std('#2b3036', 0.6), steel: std('#aab3b8', 0.35, { metalness: 0.7 }), wood: std('#c99a5f', 0.85), yellow: std('#f5c400', 0.5), white: std('#f4efe4', 0.6), red: std('#e4572e', 0.55), leaf: std('#3f9b57', 0.7) };
    this.card = carton();
    this.floor(); this.walls(); this.racks(); this.lamps(); this.belt(); this.props(); this.air();
  }

  add(geometry, material, x = 0, y = 0, z = 0, shadow = true) { const m = new THREE.Mesh(geometry, material); m.position.set(x, y, z); m.castShadow = shadow; m.receiveShadow = true; this.root.add(m); return m; }

  // many copies of one shape: [x, y, z, sx, sy, sz, turn, colour]
  many(geometry, material, list, shadow = true) {
    const mesh = new THREE.InstancedMesh(geometry, material, list.length), o = new THREE.Object3D(), c = new THREE.Color();
    list.forEach(([x, y, z, sx, sy, sz, turn = 0, color], i) => { o.position.set(x, y, z); o.scale.set(sx, sy, sz); o.rotation.set(0, 0, turn); o.updateMatrix(); mesh.setMatrixAt(i, o.matrix); if (color) mesh.setColorAt(i, c.set(color)); });
    mesh.castShadow = shadow; mesh.receiveShadow = true; mesh.frustumCulled = false; this.root.add(mesh); return mesh;
  }

  floor() {
    const map = concrete(); map.repeat.set(9, 9);
    const m = new THREE.MeshStandardMaterial({ map, roughness: 0.55 });
    this.mirror = new Mirror(m);
    this.ground = this.add(new THREE.PlaneGeometry(54, 54), m, 0, 8, 0, false);
    const line = new THREE.MeshStandardMaterial({ color: '#f2bd10', roughness: 0.6, transparent: true, opacity: 0.88, polygonOffset: true, polygonOffsetFactor: -2 });
    this.lines = [[-3.05, 6, 0.11, 13], [3.55, 6, 0.11, 13], [0.25, -0.62, 6.7, 0.11]].map(([x, y, w, h]) => this.add(new THREE.PlaneGeometry(w, h), line, x, y, 0.004, false));
    const stripe = drawn(256, 64, (g, w, h) => { g.fillStyle = '#f5c400'; g.fillRect(0, 0, w, h); g.fillStyle = '#23272b'; for (let x = -64; x < w; x += 64) { g.beginPath(); g.moveTo(x, h); g.lineTo(x + 32, h); g.lineTo(x + 96, 0); g.lineTo(x + 64, 0); g.fill(); } }, { repeat: true });
    stripe.repeat.set(5, 1);
    this.lines.push(this.add(new THREE.PlaneGeometry(DOOR.w + 0.6, 0.36), new THREE.MeshStandardMaterial({ map: stripe, roughness: 0.6 }), DOOR.x, DOOR.y - 0.6, 0.006, false));
  }

  walls() {
    const { x, w, h, y } = DOOR, P = this.paint, side = 22, tall = 9;
    for (const [a, b] of [[-side, x - w / 2], [x + w / 2, side]]) { this.add(new THREE.BoxGeometry(b - a, 0.4, tall), P.wall, (a + b) / 2, y + 0.2, tall / 2, false); this.add(new THREE.BoxGeometry(b - a, 0.46, 1.25), P.band, (a + b) / 2, y + 0.2, 0.62, false); }
    this.add(new THREE.BoxGeometry(w, 0.4, tall - h), P.wall, x, y + 0.2, h + (tall - h) / 2, false);
    // ribs of the wall panels
    this.many(new THREE.BoxGeometry(1, 1, 1), P.wall, Array.from({ length: 44 }, (_, i) => [-side + i, y - 0.03, 5.1, 0.07, 0.08, 7.7]).filter(b => Math.abs(b[0] - x) > w / 2 + 0.3), false);
    for (const e of [-1, 1]) this.add(slab(0.28, 0.5, h + 0.2, 0.05, 0.03), P.yellow, x + e * (w / 2 + 0.12), y, 0);
    this.add(soft(w + 0.52, 0.5, 0.3, 0.06), P.yellow, x, y, h + 0.14);
    // rolled-up shutter
    this.many(soft(1, 1, 1, 0.2, 2), P.steel, [0, 1, 2].map(i => [x, y + 0.12, h - 0.14 - i * 0.24, w, 0.12, 0.22]), false);
    this.views = { light: sky(false), dark: sky(true) };
    this.view = new THREE.MeshBasicMaterial({ map: this.views.light, fog: false });
    this.add(new THREE.PlaneGeometry(15, 11.25).rotateX(Math.PI / 2), this.view, x + 0.4, y + 7, 3.2, false).receiveShadow = false;
    this.pane = new THREE.MeshBasicMaterial({ fog: false });
    for (const wx of [-8.6, -5.6, 5.9, 8.9]) { this.add(soft(2.4, 0.2, 1.5, 0.08), P.white, wx, y - 0.02, 4.9, false); for (const e of [-0.56, 0.56]) this.add(new THREE.PlaneGeometry(0.98, 1.2).rotateX(Math.PI / 2), this.pane, wx + e, y - 0.14, 4.9, false); }
    const sign = drawn(512, 192, (g, a, b) => { g.fillStyle = '#23272b'; g.beginPath(); g.roundRect(0, 0, a, b, 26); g.fill(); g.fillStyle = '#f5c400'; g.font = '700 150px "Barlow Condensed"'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText('DOCK', a / 2, b / 2 + 10); });
    this.add(new THREE.PlaneGeometry(1.7, 0.64).rotateX(Math.PI / 2), new THREE.MeshStandardMaterial({ map: sign, transparent: true, roughness: 0.6 }), x, y - 0.32, h + 0.85, false);
  }

  racks() {
    const roll = dice(23), posts = [], beams = [], decks = [], boxes = [], tints = ['#dba767', '#e6b97c', '#c98f52', '#d9a05c', '#f0c78c', '#5aa7a7', '#e57f4a'];
    const levels = [0.12, 1.5, 2.9, 4.3];
    for (const [x, from, bays] of [[-5.1, 1.6, 4], [5.2, 1.2, 4], [-8.4, 0, 5], [8.6, 0, 5]]) for (let b = 0; b <= bays; b++) {
      const y = from + b * 2.5;
      for (const e of [-0.55, 0.55]) posts.push([x + e, y, 2.8, 0.11, 0.11, 5.6]);
      if (b === bays) continue;
      for (const z of levels) {
        for (const e of [-0.55, 0.55]) beams.push([x + e, y + 1.25, z, 0.07, 2.4, 0.15]);
        decks.push([x, y + 1.25, z + 0.06, 1.05, 2.4, 0.03]);
        for (let at = y + 0.2; at < y + 2.05;) { const w = 0.42 + roll() * 0.42, h = 0.4 + roll() * 0.55; if (roll() > 0.13) boxes.push([x + (roll() - 0.5) * 0.12, at + w / 2, z + 0.075 + h / 2, 0.8, w, h, (roll() - 0.5) * 0.08, tints[Math.floor(roll() * tints.length)]]); at += w + 0.05 + roll() * 0.12; }
      }
    }
    const unit = new THREE.BoxGeometry(1, 1, 1), all = carton('#fff');
    for (const [g, m, list] of [[unit, this.paint.blue, posts], [unit, this.paint.beam, beams], [unit, this.paint.steel, decks], [soft(1, 1, 1, 0.045, 1), all, boxes]]) this.many(g, m, list, false);
  }

  lamps() {
    const at = []; for (const y of [3.4, 8.2]) for (const x of [-2.3, 3]) at.push([x, y, 4.1]);
    const dome = new THREE.LatheGeometry([[0.05, 0.32], [0.09, 0.3], [0.12, 0.2], [0.3, 0.12], [0.42, -0.05], [0.4, -0.05], [0.28, 0.09], [0.02, 0.15]].map(p => new THREE.Vector2(...p)), 36).rotateX(Math.PI / 2);
    this.bulb = new THREE.MeshBasicMaterial({ fog: false });
    this.glow = at.map(([x, y, z]) => {
      this.add(dome, this.paint.band, x, y, z, false).material.side = THREE.DoubleSide; this.add(new THREE.CylinderGeometry(0.016, 0.016, 4, 6).rotateX(Math.PI / 2), this.paint.ink, x, y, z + 2.3, false);
      this.add(new THREE.SphereGeometry(0.17, 18, 12), this.bulb, x, y, z + 0.0, false);
      const l = new THREE.PointLight('#ffb765', 1, 11, 1.8); l.position.set(x, y, z - 0.3); this.root.add(l); return l;
    });
  }

  belt() {
    const { y, top, half } = BELT, P = this.paint, long = half * 2, r = 0.115;
    this.rib = drawn(64, 64, (g, w, h) => { g.fillStyle = '#353b41'; g.fillRect(0, 0, w, h); g.fillStyle = '#23282d'; g.fillRect(0, 0, 11, h); g.fillStyle = '#48505a'; g.fillRect(11, 0, 4, h); }, { repeat: true });
    this.rib.repeat.set(long / 0.2, 1);
    const s = new THREE.Shape(); s.moveTo(-half, -r); s.lineTo(half, -r); s.absarc(half, 0, r, -Math.PI / 2, Math.PI / 2); s.lineTo(-half, r); s.absarc(-half, 0, r, Math.PI / 2, Math.PI * 1.5);
    this.add(new THREE.ExtrudeGeometry(s, { depth: 0.56, bevelEnabled: false, curveSegments: 12 }).rotateX(Math.PI / 2).translate(0, 0.28, 0), new THREE.MeshStandardMaterial({ color: '#2b3036', roughness: 0.75 }), 0, y, top - r - 0.004);
    this.add(new THREE.PlaneGeometry(long, 0.56), new THREE.MeshStandardMaterial({ map: this.rib, roughness: 0.7 }), 0, y, top, false);
    for (const e of [-1, 1]) {
      this.add(soft(long + 0.34, 0.075, 0.2, 0.036), P.yellow, 0, y + e * 0.325, top - 0.09);
      for (const x of [-1.6, 0, 1.6]) { this.add(soft(0.1, 0.1, top - 0.1, 0.03), P.steel, x, y + e * 0.27, (top - 0.1) / 2); this.add(soft(0.17, 0.17, 0.05, 0.02), P.ink, x, y + e * 0.27, 0.025); }
    }
    this.many(new THREE.CylinderGeometry(1, 1, 1, 14), P.ink, Array.from({ length: 13 }, (_, i) => [-1.8 + i * 0.3, y - 0.366, top - 0.09, 0.026, 0.014, 0.026]), false);
  }

  pallet(x, y) {
    const w = this.paint.wood;
    this.many(soft(1, 1, 1, 0.1, 1), w, [...[0, 1, 2, 3, 4].map(i => [x - 0.36 + i * 0.18, y, 0.135, 0.14, 0.82, 0.032]), ...[-0.35, 0, 0.35].map(e => [x, y + e, 0.06, 0.88, 0.1, 0.1])]);
  }

  props() {
    const P = this.paint;
    // cones
    for (const [x, y] of [[-2.75, 3.4], [3.15, 2.6]]) { this.add(soft(0.36, 0.36, 0.05, 0.02), P.red, x, y, 0.03); this.add(new THREE.CylinderGeometry(0.035, 0.135, 0.52, 24).rotateX(Math.PI / 2), P.red, x, y, 0.3); this.add(new THREE.CylinderGeometry(0.075, 0.1, 0.13, 24).rotateX(Math.PI / 2), P.white, x, y, 0.33); }
    // a plant by the dock door
    this.add(new THREE.CylinderGeometry(0.28, 0.2, 0.46, 24).rotateX(Math.PI / 2), P.white, 3.1, 11.6, 0.23);
    for (let i = 0; i < 9; i++) { const leaf = this.add(new THREE.SphereGeometry(0.5, 12, 8).scale(0.24, 0.1, 1), P.leaf, 3.1 + Math.cos(i * 2.4) * 0.22, 11.6 + Math.sin(i * 2.4) * 0.22, 0.85 + (i % 3) * 0.13); leaf.rotation.set(-Math.sin(i * 2.4) * 0.5, Math.cos(i * 2.4) * 0.5, i * 2.4); }
    // boxes waiting along the lane
    const roll = dice(3), list = [];
    for (const [x, y] of [[-3.75, 4.6], [4.05, 6.6], [-3.7, 9], [4, 10]]) { this.pallet(x, y); for (let i = 0; i < 5; i++) list.push([x + (i % 2 - 0.5) * 0.42, y + (Math.floor(i / 2) % 2 - 0.5) * 0.4, i < 4 ? 0.36 : 0.76, 0.4, 0.38, 0.4, roll() * 0.12]); }
    this.many(soft(1, 1, 1, 0.045, 2), this.card, list);
  }

  // slanted light from the door and dust that floats in it
  air() {
    const beam = drawn(128, 256, (g, w, h) => { const a = g.createLinearGradient(0, 0, 0, h); a.addColorStop(0, 'rgba(255,255,255,.85)'); a.addColorStop(1, 'rgba(255,255,255,0)'); g.fillStyle = a; g.fillRect(0, 0, w, h); g.globalCompositeOperation = 'destination-in'; const b = g.createLinearGradient(0, 0, w, 0); b.addColorStop(0, 'rgba(0,0,0,0)'); b.addColorStop(0.5, '#000'); b.addColorStop(1, 'rgba(0,0,0,0)'); g.fillStyle = b; g.fillRect(0, 0, w, h); });
    this.shaft = new THREE.MeshBasicMaterial({ map: beam, transparent: true, opacity: 0.2, depthWrite: false, blending: THREE.AdditiveBlending, fog: false });
    this.shafts = [[4.6, 8.4, 1.5, -0.62], [6.2, 7.2, 1.1, -0.66], [2.4, 9.6, 0.9, -0.55]].map(([x, y, w, lean]) => { const m = this.add(new THREE.PlaneGeometry(w, 8).rotateX(Math.PI / 2), this.shaft, x, y, 3.3, false); m.receiveShadow = false; m.rotation.y = -lean; return m; });
    const roll = dice(41), n = 90, at = new Float32Array(n * 3); for (let i = 0; i < n; i++) at.set([-3 + roll() * 8, -2.5 + roll() * 7, roll() * 3.6], i * 3);
    this.dust = new THREE.Points(new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(at, 3)), new THREE.PointsMaterial({ map: drawn(32, 32, (g) => { const a = g.createRadialGradient(16, 16, 0, 16, 16, 16); a.addColorStop(0, '#fff'); a.addColorStop(1, 'rgba(255,255,255,0)'); g.fillStyle = a; g.fillRect(0, 0, 32, 32); }), color: '#ffe9bd', size: 0.035, transparent: true, opacity: 0.55, depthWrite: false, blending: THREE.AdditiveBlending }));
    this.dust.frustumCulled = false; this.root.add(this.dust);
  }

  drift(t) { this.dust.position.set(Math.sin(t * 0.11) * 0.5, Math.cos(t * 0.09) * 0.4, Math.sin(t * 0.17) * 0.18); }

  theme(dark) {
    this.view.map = this.views[dark ? 'dark' : 'light']; this.view.color.setScalar(dark ? 1.25 : 1.45);
    this.pane.color.set(dark ? '#5d7fd6' : '#ffe9bf').multiplyScalar(dark ? 1.1 : 2.4);
    this.bulb.color.set('#ffd08a').multiplyScalar(dark ? 9 : 2.2);
    for (const l of this.glow) l.intensity = dark ? 34 : 5;
    this.shaft.color.set(dark ? '#7f9cff' : '#ffdf9e'); this.shaft.opacity = dark ? 0.1 : 0.3;
    this.paint.wall.color.set(dark ? '#8d93b5' : '#eccf9c'); this.mirror.amount.value = dark ? 0.8 : 0.62;
  }
}
