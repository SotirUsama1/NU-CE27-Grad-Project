// Lines on the floor: the way ahead of a robot (moving arrows) and the way behind it (fading).
import * as THREE from 'three';
import { drawn } from './shapes.js';

let arrows = null;
const MAX = 600;

export class Ribbon {
  constructor({ flow = false } = {}) {
    arrows ??= drawn(64, 64, (g, w, h) => {
      g.fillStyle = 'rgba(255,255,255,.42)'; g.fillRect(0, 10, w, h - 20);
      g.strokeStyle = '#fff'; g.lineWidth = 13; g.lineJoin = 'round'; g.lineCap = 'round';
      g.beginPath(); g.moveTo(22, 17); g.lineTo(42, 32); g.lineTo(22, 47); g.stroke();
    }, { repeat: true });
    const g = this.geometry = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(MAX * 6), 3).setUsage(THREE.DynamicDrawUsage));
    g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(MAX * 4), 2).setUsage(THREE.DynamicDrawUsage));
    g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(MAX * 8).fill(1), 4).setUsage(THREE.DynamicDrawUsage));
    const index = [];
    for (let i = 0; i < MAX - 1; i++) index.push(i * 2, i * 2 + 1, i * 2 + 2, i * 2 + 1, i * 2 + 3, i * 2 + 2);
    g.setIndex(index);
    this.texture = flow ? arrows.clone() : null;
    this.mesh = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: this.texture, transparent: true, vertexColors: true, depthWrite: false, side: THREE.DoubleSide }));
    this.mesh.frustumCulled = false;
    this.mesh.visible = false;
  }

  // points [[x, y], ...]; the arrows are measured from the far end, so they stay put as the robot eats the line
  set(points, width, { z = 0.03, fade = false } = {}) {
    const p = points ? tidy(points) : [];
    this.mesh.visible = p.length > 1;
    if (p.length < 2) return;
    const { position, uv, color } = this.geometry.attributes, rest = [0];
    for (let i = p.length - 1; i > 0; i--) rest.unshift(rest[0] + Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]));
    for (let i = 0; i < p.length; i++) {
      const a = p[Math.max(0, i - 1)], b = p[Math.min(p.length - 1, i + 1)], l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
      const nx = -(b[1] - a[1]) / l * width / 2, ny = (b[0] - a[0]) / l * width / 2;
      position.setXYZ(i * 2, p[i][0] + nx, p[i][1] + ny, z);
      position.setXYZ(i * 2 + 1, p[i][0] - nx, p[i][1] - ny, z);
      uv.setXY(i * 2, -rest[i] / (width * 1.25), 1); uv.setXY(i * 2 + 1, -rest[i] / (width * 1.25), 0);
      const alpha = fade ? i / (p.length - 1) * 0.4 : 1;
      color.setXYZW(i * 2, 1, 1, 1, alpha); color.setXYZW(i * 2 + 1, 1, 1, 1, alpha);
    }
    position.needsUpdate = uv.needsUpdate = color.needsUpdate = true;
    this.geometry.setDrawRange(0, (p.length - 1) * 6);
  }

  flow(now) { if (this.texture) this.texture.offset.x = -(now * 0.9) % 1; }
  color(c) { this.mesh.material.color.set(c); }
}

// corner cutting twice, and no two points closer than a few centimetres
function tidy(points) {
  let p = points.filter((q, i) => i === 0 || Math.hypot(q[0] - points[i - 1][0], q[1] - points[i - 1][1]) > 0.12);
  if (p.length > MAX / 2) { const n = Math.ceil(p.length / (MAX / 2)); p = p.filter((_, i) => i % n === 0 || i === p.length - 1); }
  if (p.length < 3) return p;
  const out = [p[0]];
  for (let i = 0; i < p.length - 1; i++) {
    const [a, b] = [p[i], p[i + 1]];
    out.push([a[0] * 0.75 + b[0] * 0.25, a[1] * 0.75 + b[1] * 0.25], [a[0] * 0.25 + b[0] * 0.75, a[1] * 0.25 + b[1] * 0.75]);
  }
  out.push(p.at(-1));
  return out.slice(0, MAX);
}
