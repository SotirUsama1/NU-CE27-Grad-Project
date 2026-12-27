// Small helpers for building the warehouse. Everything is in the map's own metres: x east, y north, z up.
import * as THREE from 'three';

export const mat = (color, more = {}) => new THREE.MeshLambertMaterial({ color, ...more });

const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), P = new THREE.Vector3(), S = new THREE.Vector3(), UP = new THREE.Vector3(0, 0, 1);
export const place = (x, y, z, sx, sy, sz, yaw = 0) => M.compose(P.set(x, y, z), Q.setFromAxisAngle(UP, yaw), S.set(sx, sy, sz));

// many blocks in one draw call; list of [x, y, z, sx, sy, sz, yaw]
export function many(material, list, { shadow = true, geometry = new THREE.BoxGeometry(1, 1, 1) } = {}) {
  const mesh = new THREE.InstancedMesh(geometry, material, list.length);
  list.forEach((b, i) => mesh.setMatrixAt(i, place(...b)));
  mesh.castShadow = shadow;
  mesh.receiveShadow = true;
  mesh.frustumCulled = false;
  return mesh;
}

// a rounded slab lying flat: length along x, width along y, bottom at z = 0
export function slab(length, width, height, radius = 0.08, bevel = 0.02) {
  const l = length / 2 - bevel, w = width / 2 - bevel, r = Math.min(radius, l, w), s = new THREE.Shape();
  s.moveTo(-l + r, -w); s.lineTo(l - r, -w); s.quadraticCurveTo(l, -w, l, -w + r); s.lineTo(l, w - r); s.quadraticCurveTo(l, w, l - r, w);
  s.lineTo(-l + r, w); s.quadraticCurveTo(-l, w, -l, w - r); s.lineTo(-l, -w + r); s.quadraticCurveTo(-l, -w, -l + r, -w);
  const g = new THREE.ExtrudeGeometry(s, { depth: Math.max(0.001, height - 2 * bevel), bevelEnabled: bevel > 0, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 2, curveSegments: 5 });
  return g.translate(0, 0, bevel);
}

// a picture drawn on a canvas, used as a texture
export function drawn(w, h, paint, { repeat = false } = {}) {
  const canvas = document.createElement('canvas');
  canvas.width = w; canvas.height = h;
  paint(canvas.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(canvas);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  if (repeat) t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}

// paint on the floor: a flat picture w x h metres at x, y
export function decal(texture, x, y, w, h, z = 0.012, yaw = 0, opacity = 1) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: texture, transparent: true, opacity, depthWrite: false }));
  m.position.set(x, y, z);
  m.rotation.z = yaw;
  return m;
}
