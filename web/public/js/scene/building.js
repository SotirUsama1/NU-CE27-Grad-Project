// The part of the warehouse that does not move: floor, walls, racks, boxes, belt, truck.
import * as THREE from 'three';
import { decal, drawn, many, mat, place, slab } from './shapes.js';

export const TONES = {
  light: { sky: '#e6e7e4', yard: '#c9cbc8', floor: '#dddeda', joint: '#cfd1cc', wall: '#a9afb4', post: '#5f7690', beam: '#c4906a', deck: '#b9bcbb', wood: '#c9ae88', wrap: '#c5ced4', belt: '#3f454b', frame: '#8d959b', truck: '#f3f4f2', bed: '#a5acb1', tyre: '#2b2f33', paint: '#e2b400', panel: '#50657c', sun: 2.0, fill: 1.75, tint: '#ffffff' },
  dark: { sky: '#121417', yard: '#17191c', floor: '#2a2d31', joint: '#23262a', wall: '#454b52', post: '#50657d', beam: '#96694a', deck: '#4d5358', wood: '#77634b', wrap: '#5b646c', belt: '#16181a', frame: '#565d64', truck: '#8d9499', bed: '#4a5056', tyre: '#0e0f11', paint: '#a98500', panel: '#3c4d61', sun: 1.7, fill: 1.6, tint: '#b8b2aa' },
};

export class Building {
  constructor(world) {
    this.world = world;
    this.group = new THREE.Group();
    this.paint = {};
    for (const k of ['yard', 'floor', 'wall', 'post', 'beam', 'deck', 'wood', 'wrap', 'belt', 'frame', 'truck', 'bed', 'tyre']) this.paint[k] = mat('#fff');
    this.floor();
    this.walls();
    this.racks();
    this.boxes();
    this.dock();
  }

  add(...things) { this.group.add(...things); return things[0]; }

  floor() {
    const yard = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), this.paint.yard);
    yard.position.set(10, 10, -0.03);
    const inside = new THREE.Mesh(new THREE.PlaneGeometry(39.4, 40), this.paint.floor);
    inside.position.set(10.3, 9.9, 0);
    yard.receiveShadow = inside.receiveShadow = true;
    this.add(yard, inside);
    const joints = [];
    for (let k = -5; k <= 25; k += 5) joints.push([k, 9.9, 0.003, 0.035, 40, 0.004], [10.3, k, 0.003, 39.4, 0.035, 0.004]);
    this.paint.joint = new THREE.MeshBasicMaterial();
    this.add(many(this.paint.joint, joints, { shadow: false }));
  }

  walls() {
    const walls = [], stacks = [], low = [];
    for (const [kind, x, y, sx, sy, yaw, top] of this.world.obstacles) {
      if (kind !== 'wall') continue;
      if (top > 3) walls.push([x, y, top / 2, sx, sy, top, yaw]);
      else (top > 1 ? stacks : low).push([x, y, sx, sy, yaw, top]);
    }
    this.add(many(this.paint.wall, walls));
    // pallets: wood below, wrapped goods on top where the stack is tall
    const wood = [], goods = [];
    for (const [x, y, sx, sy, yaw, top] of [...stacks, ...low]) {
      const c = Math.cos(yaw), s = Math.sin(yaw), at = (dx, dy) => [x + dx * c - dy * s, y + dx * s + dy * c];
      const h = top > 1 ? 0.16 : top;
      for (let i = 0; i < 7; i++) wood.push([...at(((i + 0.5) / 7 - 0.5) * sx, 0), h - 0.03, sx / 7 * 0.72, sy, 0.05, yaw]);
      for (const d of [-0.42, 0, 0.42]) wood.push([...at(0, d * sy), (h - 0.05) / 2, sx, 0.12, h - 0.05, yaw]);
      if (top > 1) for (const [dx, dy] of [[-0.25, -0.25], [0.25, -0.25], [-0.25, 0.25], [0.25, 0.25]]) {
        const cut = ((dx > 0) + (dy > 0) * 2 + Math.round(x)) % 3 * 0.12;
        goods.push([...at(dx * sx, dy * sy), h + (top - h - cut) / 2, sx * 0.47, sy * 0.47, top - h - cut, yaw]);
      }
    }
    this.add(many(this.paint.wood, wood), many(this.paint.wrap, goods));
  }

  racks() {
    const posts = [], beams = [], decks = [], lines = [];
    for (const [x, y, yaw, depth, length, shelves, at] of Object.values(this.world.racks)) {
      const c = Math.cos(yaw), s = Math.sin(yaw), to = (dx, dy) => [x + dx * c - dy * s, y + dx * s + dy * c];
      const top = Math.max(...shelves) + 0.42;
      for (const p of at) for (const e of [-1, 1]) posts.push([...to(e * (depth / 2 - 0.03), p), top / 2, 0.06, 0.06, top, yaw]);
      for (const z of shelves) {
        for (const e of [-1, 1]) beams.push([...to(e * (depth / 2 - 0.02), 0), z - 0.05, 0.05, length, 0.09, yaw]);
        decks.push([...to(0, 0), z - 0.03, depth - 0.08, length - 0.06, 0.03, yaw]);
      }
      const a = depth / 2 + 0.24, b = length / 2 + 0.24;
      for (const e of [-1, 1]) lines.push([...to(e * a, 0), 0.006, 0.07, 2 * b + 0.07, 0.006, yaw], [...to(0, e * b), 0.006, 2 * a, 0.07, 0.006, yaw]);
    }
    this.paint.paint = new THREE.MeshBasicMaterial();
    this.add(many(this.paint.post, posts), many(this.paint.beam, beams), many(this.paint.deck, decks), many(this.paint.paint, lines, { shadow: false }));
  }

  boxes() {
    this.cardboard = drawn(128, 128, (g, w, h) => {
      g.fillStyle = '#fff'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#ece2d2'; g.fillRect(0, h * 0.44, w, h * 0.12);
      g.strokeStyle = 'rgba(70,45,15,.35)'; g.lineWidth = 3; g.strokeRect(1.5, 1.5, w - 3, h - 3);
      g.fillStyle = '#fffdf7'; g.fillRect(w * 0.56, h * 0.62, w * 0.32, h * 0.24);
      g.fillStyle = '#6b5a45'; for (let i = 0; i < 6; i++) g.fillRect(w * (0.6 + i * 0.042), h * 0.67, i % 2 ? 2 : 3, h * 0.13);
    });
    this.paint.box = mat('#fff', { map: this.cardboard });
    this.ids = Object.keys(this.world.boxes);
    this.index = Object.fromEntries(this.ids.map((id, i) => [id, i]));
    this.stock = this.add(many(this.paint.box, this.ids.map(id => this.boxPlace(id))));
    const c = new THREE.Color();
    this.ids.forEach((id, i) => this.stock.setColorAt(i, c.setHSL(0.088 + (i * 7 % 5) * 0.004, 0.36, 0.63 + (i * 13 % 9) * 0.012)));
    this.away = [];
  }

  boxPlace(id) {
    const { pos: [x, y, z, yaw], size } = this.world.boxes[id];
    return [x, y, z, ...size, yaw];
  }

  // the boxes of the mission are drawn one by one elsewhere; take them out of the stock
  without(ids) {
    for (const id of this.away) this.stock.setMatrixAt(this.index[id], place(...this.boxPlace(id)));
    for (const id of ids) this.stock.setMatrixAt(this.index[id], place(0, 0, -5, 0.001, 0.001, 0.001));
    this.away = [...ids];
    this.stock.instanceMatrix.needsUpdate = true;
  }

  dock() {
    const frame = [], bed = [], wheels = [];
    for (const [kind, x, y, sx, sy, yaw, top] of this.world.obstacles) {
      if (kind === 'conveyor' && sy < 0.5) frame.push([x, y, sx < 0.1 ? top / 2 : 0.66, sx, sy, sx < 0.1 ? top : 0.14, yaw]);
      if (kind === 'truck' && sx === 0.56) wheels.push([x, y, 0.28, 0.56, 0.24, 0.56, yaw]);
      else if (kind === 'truck' && sx < 5 && top > 2) this.cab(x, y, sx, sy, top, yaw);
      else if (kind === 'truck') bed.push([x, y, top / 2 + 0.1, sx, sy, sx > 5 && sx < 6 ? 0.2 : 0.14, yaw].map((v, i) => (i === 2 && sx > 5 && sx < 6 ? 0.5 : v)));
    }
    this.add(many(this.paint.frame, frame), many(this.paint.bed, bed));
    const tyre = new THREE.CylinderGeometry(0.5, 0.5, 1, 20);
    this.add(many(this.paint.tyre, wheels, { geometry: tyre }));
    this.beltFace = drawn(64, 64, (g, w, h) => { g.fillStyle = '#fff'; g.fillRect(0, 0, w, h); g.fillStyle = 'rgba(0,0,0,.28)'; g.fillRect(0, 0, w, 5); g.fillStyle = 'rgba(255,255,255,1)'; }, { repeat: true });
    this.beltFace.repeat.set(1, 6.45 / 0.3);
    this.paint.belt.map = this.beltFace;
    const belt = new THREE.Mesh(new THREE.PlaneGeometry(0.9, 6.45), this.paint.belt);
    belt.position.set(-1.34, 28.38, 0.63);
    belt.receiveShadow = true;
    const under = new THREE.Mesh(new THREE.BoxGeometry(0.9, 6.45, 0.12), this.paint.frame);
    under.position.set(-1.34, 28.38, 0.565);
    under.castShadow = true;
    this.add(belt, under);
  }

  cab(x, y, sx, sy, top, yaw) {
    const cab = new THREE.Group();
    const body = new THREE.Mesh(slab(sx, sy, top - 0.35, 0.18, 0.05), this.paint.truck);
    body.position.z = 0.35; body.castShadow = true;
    const glass = new THREE.Mesh(new THREE.BoxGeometry(0.04, sy - 0.3, 0.7), this.paint.tyre);
    glass.position.set(sx / 2, 0, 1.75);
    const roof = new THREE.Mesh(slab(0.7, sy - 0.5, 0.08, 0.1, 0.02), this.paint.bed);
    roof.position.set(-0.3, 0, top);
    cab.add(body, glass, roof);
    cab.position.set(x, y, 0); cab.rotation.z = yaw;
    this.add(cab);
  }

  // signs painted on the floor; needs the fonts, so it is called once they are there
  signs() {
    const sign = (text, sub) => drawn(256, 256, (g, w, h) => {
      g.fillStyle = '#fff'; g.beginPath(); g.roundRect(6, 6, w - 12, h - 12, 18); g.fill();
      g.globalCompositeOperation = 'destination-out';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      g.font = `700 ${sub ? 200 : 210}px "Barlow Condensed"`; g.fillText(text, w / 2, h / 2 + 10);
      g.globalCompositeOperation = 'source-over';
    });
    const words = (text, w = 512, h = 128) => drawn(w, h, g => {
      g.fillStyle = '#fff'; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.font = `700 ${h * 0.86}px "Barlow Condensed"`; g.fillText(text, w / 2, h / 2 + 6);
    });
    this.signage = [];
    const put = (tone, m) => { this.signage.push([tone, m]); this.add(m); };
    // the letter in the open corner of its zone, clear of the lanes robots use most
    for (const [z, x, y] of [['A', -6.4, -2.6], ['B', 22.6, -6.3], ['C', 26.3, 22.4], ['D', 3.3, 24.2]]) put('panel', decal(sign(z), x, y, 2.6, 2.6));
    const { staging } = this.world.places;
    const pad = drawn(256, 256, (g, w, h) => { g.strokeStyle = '#fff'; g.lineWidth = 10; g.strokeRect(12, 12, w - 24, h - 24); });
    put('paint', decal(pad, staging.x + 0.9, staging.y, 2.2, 2.6));
    put('paint', decal(words('STAGING'), staging.x + 0.95, staging.y - 1.62, 2.3, 0.575));
    put('paint', decal(words('DOCK'), -3.35, 26.7, 2.0, 0.6));
    const homes = drawn(256, 256, (g, w) => { g.strokeStyle = '#fff'; g.lineWidth = 14; g.beginPath(); g.arc(w / 2, w / 2, w / 2 - 16, 0, 7); g.stroke(); });
    for (const id of this.world.robotIds) { const [x, y] = this.world.robots[id].home; put('paint', decal(homes, x, y, 1.5, 1.5, 0.01)); }
    if (this.tones) this.theme(this.tones);
  }

  theme(t) {
    this.tones = t;
    for (const k in this.paint) if (t[k]) this.paint[k].color.set(t[k]);
    this.paint.box.color.set(t.tint);
    this.paint.belt.color.set(t.belt);
    for (const [tone, m] of this.signage ?? []) m.material.color.set(t[tone]);
  }

  move(t) { this.beltFace.offset.y = -(t * 0.3 / 0.3) % 1; }
}
