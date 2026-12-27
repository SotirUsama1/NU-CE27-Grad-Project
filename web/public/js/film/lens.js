// The camera lens: soft shade in corners, a blurred far background, light that bleeds a little, and film colours.
import * as THREE from 'three';

const VERT = 'varying vec2 v; void main() { v = uv; gl_Position = vec4(position.xy, 0., 1.); }';
const NOISE = 'float grain(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(.06711056, .00583715)))); }';
const DEPTH = `uniform sampler2D deep; uniform mat4 inv; vec3 spot(vec2 u) { vec4 p = inv * vec4(vec3(u, texture2D(deep, u).x) * 2. - 1., 1.); return p.xyz / p.w; }`;

const SHADE = `varying vec2 v; ${DEPTH} ${NOISE} uniform vec2 px; uniform float unit;
void main() {
  vec3 p = spot(v);
  if (-p.z > 24.) { gl_FragColor = vec4(1.); return; }
  vec3 r = spot(v + vec2(px.x, 0.)) - p, l = p - spot(v - vec2(px.x, 0.)), t = spot(v + vec2(0., px.y)) - p, b = p - spot(v - vec2(0., px.y));
  vec3 n = normalize(cross(abs(r.z) < abs(l.z) ? r : l, abs(t.z) < abs(b.z) ? t : b));
  float a = grain(gl_FragCoord.xy) * 6.2832, dark = 0., reach = .42;
  for (int i = 0; i < 9; i++) {
    float f = (float(i) + .5) / 9., w = a + float(i) * 2.39996;
    vec3 d = spot(v + vec2(cos(w), sin(w)) * f * reach * unit / -p.z * vec2(px.x / px.y, 1.)) - p;
    float far = length(d);
    dark += max(0., dot(n, d) / (far + 1e-4) - .12) * smoothstep(reach * 1.4, reach * .2, far);
  }
  gl_FragColor = vec4(vec3(clamp(1. - dark / 9. * 2.1, 0., 1.)), 1.);
}`;

// half size: colour, and how far out of focus it is
const FOCUS = `varying vec2 v; ${DEPTH} uniform sampler2D map, shade; uniform vec2 px, focus;
void main() {
  float s = texture2D(shade, v).x, far = -spot(v).z;
  gl_FragColor = vec4(min(texture2D(map, v).rgb, vec3(14.)) * s, clamp((far - focus.x) / focus.y, 0., 1.) + clamp((focus.x - 6.1 - far) / 1.6, 0., 1.));
}`;
const EVEN = `varying vec2 v; uniform sampler2D map; uniform vec2 px; void main() { float s = 0.; for (int x = 0; x < 2; x++) for (int y = 0; y < 2; y++) s += texture2D(map, v + (vec2(x, y) * 2. - 1.) * px).x; gl_FragColor = vec4(vec3(s / 4.), 1.); }`;
const BLUR = `varying vec2 v; uniform sampler2D map; uniform vec2 px; uniform float size; ${NOISE}
void main() {
  vec4 me = texture2D(map, v); vec3 sum = me.rgb; float n = 1., a = grain(gl_FragCoord.xy) * 6.2832;
  for (int i = 1; i < 26; i++) {
    float f = sqrt(float(i) / 25.), w = a + float(i) * 2.39996;
    vec4 c = texture2D(map, v + vec2(cos(w), sin(w)) * f * size * max(me.a, .12) * px);
    float k = smoothstep(f * .8 - .25, f * .8 + .1, c.a) * (.15 + c.a); sum += c.rgb * k; n += k;
  }
  gl_FragColor = vec4(sum / n, me.a);
}`;
const DOWN = `varying vec2 v; uniform sampler2D map; uniform vec2 px; uniform float cut;
void main() { vec3 c = vec3(0.); for (int x = 0; x < 2; x++) for (int y = 0; y < 2; y++) c += texture2D(map, v + (vec2(x, y) * 2. - 1.) * px).rgb; c /= 4.; float l = max(c.r, max(c.g, c.b)); gl_FragColor = vec4(c * max(0., l - cut) / max(l, 1e-3), 1.); }`;
const UP = `varying vec2 v; uniform sampler2D map; uniform vec2 px;
void main() { vec3 c = vec3(0.); for (int x = -1; x < 2; x++) for (int y = -1; y < 2; y++) c += texture2D(map, v + vec2(x, y) * px).rgb * (x == 0 ? 2. : 1.) * (y == 0 ? 2. : 1.); gl_FragColor = vec4(c / 16., 1.); }`;
const FILM = `varying vec2 v; uniform sampler2D map, soft, shade, bleed; uniform vec2 px, calm; uniform vec3 tintLow, tintHigh, veil; uniform float bright, spread, open, rich; ${NOISE}
vec3 aces(vec3 c) { c = mat3(.59719, .076, .0284, .35458, .90834, .13383, .04823, .01566, .83777) * c; c = (c * (c + .0245786) - .000090537) / (c * (.983729 * c + .432951) + .238081); return clamp(mat3(1.60475, -.10208, -.00327, -.53108, 1.10813, -.07276, -.07367, -.00605, 1.07602) * c, 0., 1.); }
void main() {
  vec4 b = texture2D(soft, v); float s = texture2D(shade, v).x;
  b.rgb = b.rgb * .28 + .18 * (texture2D(soft, v + px * vec2(1.3, .5)).rgb + texture2D(soft, v + px * vec2(-.5, 1.3)).rgb + texture2D(soft, v + px * vec2(-1.3, -.5)).rgb + texture2D(soft, v + px * vec2(.5, -1.3)).rgb);
  vec3 c = mix(texture2D(map, v).rgb * s, b.rgb, smoothstep(.02, .2, b.a));
  c += texture2D(bleed, v).rgb * spread;
  c = aces(c * bright);
  float l = dot(c, vec3(.2126, .7152, .0722));
  c = mix(vec3(l), c, rich); c *= mix(tintLow, tintHigh, smoothstep(0., .75, l));
  vec2 q = v - .5; c *= 1. - dot(q, q) * .55;
  // the side with the words stays quiet
  c = mix(c, veil, calm.x * (1. - smoothstep(calm.y * .45, calm.y, v.x)));
  c = mix(veil, c, open);
  c = mix(c * 12.92, 1.055 * pow(max(c, 0.), vec3(1. / 2.4)) - .055, step(.0031308, c));
  gl_FragColor = vec4(c + (grain(gl_FragCoord.xy) - .5) / 200., 1.);
}`;

export class Lens {
  constructor(renderer) {
    this.renderer = renderer;
    const half = { type: THREE.HalfFloatType, depthBuffer: false };
    this.sharp = new THREE.WebGLRenderTarget(2, 2, { type: THREE.HalfFloatType, samples: 4, depthTexture: new THREE.DepthTexture(2, 2, THREE.UnsignedIntType) });
    this.rough = new THREE.WebGLRenderTarget(2, 2, { depthBuffer: false });
    this.shade = new THREE.WebGLRenderTarget(2, 2, { depthBuffer: false });
    this.near = new THREE.WebGLRenderTarget(2, 2, half); this.soft = new THREE.WebGLRenderTarget(2, 2, half);
    this.steps = [0, 1, 2, 3, 4].map(() => new THREE.WebGLRenderTarget(2, 2, half));
    const pass = (fragmentShader, uniforms, more) => new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader, uniforms: Object.fromEntries(Object.entries(uniforms).map(([k, value]) => [k, { value }])), depthTest: false, depthWrite: false, ...more });
    const v2 = () => new THREE.Vector2(), deep = this.sharp.depthTexture, map = this.sharp.texture;
    this.pass = {
      shade: pass(SHADE, { deep, inv: new THREE.Matrix4(), px: v2(), unit: 1 }),
      even: pass(EVEN, { map: this.rough.texture, px: v2() }),
      focus: pass(FOCUS, { deep, inv: new THREE.Matrix4(), map, shade: this.shade.texture, px: v2(), focus: new THREE.Vector2(9.5, 7) }),
      blur: pass(BLUR, { map: this.near.texture, px: v2(), size: 9 }),
      down: pass(DOWN, { map: null, px: v2(), cut: 0 }), up: pass(UP, { map: null, px: v2() }, { blending: THREE.AdditiveBlending, transparent: true }),
      film: pass(FILM, { map, soft: this.soft.texture, shade: this.shade.texture, bleed: this.steps[0].texture, px: v2(), calm: v2(), tintLow: new THREE.Color(), tintHigh: new THREE.Color(), veil: new THREE.Color(), bright: 1, spread: 0.05, rich: 1.1, open: 1 }),
    };
    this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2)); this.quad.frustumCulled = false;
    this.flat = new THREE.Scene(); this.flat.add(this.quad); this.eye = new THREE.Camera();
  }

  get film() { return this.pass.film.uniforms; }

  size(w, h) {
    const fit = (t, d) => t.setSize(Math.max(1, Math.round(w / d)), Math.max(1, Math.round(h / d)));
    fit(this.sharp, 1); fit(this.shade, 2); fit(this.rough, 2); fit(this.near, 2); fit(this.soft, 2); this.steps.forEach((t, i) => fit(t, 4 << i));
    for (const k of ['shade', 'even', 'focus', 'blur', 'film']) this.pass[k].uniforms.px.value.set(1 / this.shade.width, 1 / this.shade.height);
    this.pass.blur.uniforms.size.value = h / 175;
  }

  run(pass, target, clear = true) { const r = this.renderer; r.autoClear = clear; this.quad.material = pass; r.setRenderTarget(target); r.render(this.flat, this.eye); r.autoClear = true; }

  shoot(scene, camera) {
    const r = this.renderer, p = this.pass;
    r.setRenderTarget(this.sharp); r.render(scene, camera);
    p.shade.uniforms.inv.value.copy(camera.projectionMatrixInverse); p.focus.uniforms.inv.value.copy(camera.projectionMatrixInverse);
    p.shade.uniforms.unit.value = camera.projectionMatrix.elements[5] / 2;
    this.run(p.shade, this.rough); this.run(p.even, this.shade); this.run(p.focus, this.near); this.run(p.blur, this.soft);
    this.steps.forEach((t, i) => { const from = i ? this.steps[i - 1] : this.soft; p.down.uniforms.map.value = from.texture; p.down.uniforms.px.value.set(0.5 / from.width, 0.5 / from.height); p.down.uniforms.cut.value = i ? 0 : 0.8; this.run(p.down, t); });
    for (let i = this.steps.length - 1; i > 0; i--) { const from = this.steps[i]; p.up.uniforms.map.value = from.texture; p.up.uniforms.px.value.set(1 / from.width, 1 / from.height); this.run(p.up, this.steps[i - 1], false); }
    this.run(p.film, null);
  }

  close() { for (const t of [this.sharp, this.shade, this.rough, this.near, this.soft, ...this.steps]) t.dispose(); for (const k in this.pass) this.pass[k].dispose(); }
}
