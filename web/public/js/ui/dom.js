// h('div.card', { onclick }, 'text', child): text always goes in as text, never as markup.
export function h(what, props = {}, ...children) {
  const [tag, ...classes] = what.split('.');
  const e = document.createElement(tag || 'div');
  if (classes.length) e.className = classes.join(' ');
  for (const [k, v] of Object.entries(props ?? {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'style') for (const [p, x] of Object.entries(v)) e.style.setProperty(p, x);
    else if (k === 'data') Object.assign(e.dataset, v);
    else if (k in e && typeof v !== 'string') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...children.flat(Infinity).filter(c => c != null && c !== false));
  return e;
}

const NS = 'http://www.w3.org/2000/svg';
export function s(tag, props = {}, ...children) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(props)) if (v != null) e.setAttribute(k, v);
  e.append(...children);
  return e;
}

export const setText = (e, text) => { if (e.textContent !== text) e.textContent = text; };
export const setData = (e, key, value) => { const v = String(value); if (e.dataset[key] !== v) e.dataset[key] = v; };

// ---- icons: 20 x 20, drawn with one line width

const PATHS = {
  play: '<path d="M6.5 4.2v11.6l9-5.8z" fill="currentColor"/>', pause: '<path d="M7 4.5v11M13 4.5v11" stroke-width="2.6"/>',
  again: '<path d="M4.5 10a5.5 5.5 0 1 0 1.9-4.2M4.2 3.4v3.1h3.1"/>',
  sun: '<circle cx="10" cy="10" r="3.2"/><path d="M10 2.6v1.8M10 15.6v1.8M2.6 10h1.8M15.6 10h1.8M4.8 4.8l1.2 1.2M14 14l1.2 1.2M4.8 15.2 6 14M14 6l1.2-1.2"/>',
  moon: '<path d="M16 11.6A6.4 6.4 0 0 1 8.4 4a6.4 6.4 0 1 0 7.6 7.6z"/>',
  map: '<path d="M3 5.2 7.6 3.4l4.8 1.8L17 3.4v11.4l-4.6 1.8-4.8-1.8L3 16.6zM7.6 3.4v11.4M12.4 5.2v11.4"/>',
  cube: '<path d="m10 2.8 6.2 3.5v7.4L10 17.2l-6.2-3.5V6.3zM3.8 6.3 10 9.8l6.2-3.5M10 9.8v7.4"/>',
  follow: '<circle cx="10" cy="10" r="2"/><path d="M3.5 7V3.5H7M13 3.5h3.5V7M16.5 13v3.5H13M7 16.5H3.5V13"/>',
  plus: '<path d="M10 4.5v11M4.5 10h11"/>', minus: '<path d="M4.5 10h11"/>', close: '<path d="m5 5 10 10M15 5 5 15"/>',
  fit: '<path d="M3.5 7.5v-4h4M12.5 3.5h4v4M16.5 12.5v4h-4M7.5 16.5h-4v-4"/>',
  pick: '<path d="M4 12.5v4h12v-4M10 12.6V3.6M6.4 7 10 3.4 13.6 7"/>', place: '<path d="M4 12.5v4h12v-4M10 3.4v9M6.4 9 10 12.6 13.6 9"/>',
  look: '<circle cx="8.8" cy="8.8" r="5"/><path d="m12.6 12.6 4 4"/>', go: '<path d="M3.5 10h12.4M11.4 5.4 16 10l-4.6 4.6"/>',
  lock: '<rect x="4.6" y="8.8" width="10.8" height="7.6" rx="1.6"/><path d="M7 8.6V6.4a3 3 0 0 1 6 0v2.2"/>',
  check: '<path d="m4.4 10.6 3.8 3.8 7.6-8.6" stroke-width="2.1"/>', alert: '<path d="M10 3.2 17.4 16H2.6zM10 8v3.8M10 13.6v.4"/>',
  person: '<circle cx="10" cy="6.6" r="3"/><path d="M4 16.8c.4-3.4 2.8-5.2 6-5.2s5.6 1.8 6 5.2"/>',
  note: '<path d="M4.5 3.5h11v9.2l-3.8 3.8H4.5zM15.4 12.8h-3.8v3.6M7.4 7.2h5.2M7.4 10.2h3"/>',
  plan: '<rect x="7.2" y="2.8" width="5.6" height="4" rx="1"/><rect x="2.6" y="13.2" width="5.6" height="4" rx="1"/><rect x="11.8" y="13.2" width="5.6" height="4" rx="1"/><path d="M10 6.8V10M5.4 13.2V10h9.2v3.2"/>',
  rules: '<path d="M10 2.8 16 5v4.6c0 3.8-2.4 6.3-6 7.6-3.6-1.3-6-3.8-6-7.6V5zM7.2 9.8l2 2 3.6-3.9"/>',
  swap: '<path d="M4 7h11M12 3.8 15.3 7 12 10.2M16 13H5M8 9.8 4.7 13 8 16.2"/>',
  hand: '<path d="M3.5 6.5h6M3.5 10h4M3.5 13.5h6M12 6.5l4.5 3.5L12 13.5"/>',
  up: '<path d="M10 16V4.6M5 9.4l5-5 5 5" stroke-width="2.2"/>',
  help: '<circle cx="10" cy="10" r="7"/><path d="M7.8 8a2.2 2.2 0 1 1 3.2 2c-.7.4-1 .8-1 1.5M10 13.7v.3"/>',
  runs: '<path d="M3.4 4.5h13.2v11H3.4zM3.4 8h13.2M8.4 10.2v3.2l2.9-1.6z"/>', live: '<circle cx="10" cy="10" r="1.8" fill="currentColor"/><path d="M6 14a5.6 5.6 0 0 1 0-8M14 6a5.6 5.6 0 0 1 0 8M3.6 16.4a9 9 0 0 1 0-12.8M16.4 3.6a9 9 0 0 1 0 12.8"/>',
  camera: '<path d="M3 6.2h3.2l1.3-2h5l1.3 2H17v9.4H3z"/><circle cx="10" cy="10.7" r="2.7"/>', stop: '<rect x="5" y="5" width="10" height="10" rx="1.5" fill="currentColor"/>',
  ideas: '<path d="M7.4 14.2h5.2M8.2 16.8h3.6M10 3a5 5 0 0 0-3 9c.4.4.6.9.6 1.4h4.8c0-.5.2-1 .6-1.4A5 5 0 0 0 10 3z"/>', box: '<path d="M3.6 6.4 10 3.4l6.4 3v7.2L10 16.6l-6.4-3zM3.6 6.4l6.4 3 6.4-3M10 9.4v7.2"/>',
};
export function icon(name, size = 20) {
  const e = s('svg', { viewBox: '0 0 20 20', width: size, height: size, class: 'icon', 'aria-hidden': 'true' });
  e.innerHTML = PATHS[name] ?? '';
  return e;
}

// a carton drawn in three tones, with its label; tilt and arrow say what happens to it
export function cartonArt(size = 34, sign = null) {
  const e = s('svg', { viewBox: '0 0 40 40', width: size, height: size, class: 'carton', 'aria-hidden': 'true' });
  e.innerHTML = `<path d="M20 5 35 12.5 20 20 5 12.5z" fill="#f0c98d"/><path d="M5 12.5 20 20v16L5 28.5z" fill="#d6a05b"/><path d="M35 12.5 20 20v16l15-7.5z" fill="#b97f3c"/><path d="M12 9 27 16.5v5l-3 1.5v-5L9 10.5z" fill="#fff2d8" opacity=".75"/><path d="m23.5 27.5 7-3.5v4.5l-7 3.5z" fill="#fff"/>${
    { in: '<g class="sign"><circle cx="31" cy="9" r="8"/><path d="M31 5v7.5M27.8 9.5 31 12.7l3.2-3.2"/></g>', out: '<g class="sign"><circle cx="31" cy="9" r="8"/><path d="M31 13V5.5M27.8 8.7 31 5.5l3.2 3.2"/></g>' }[sign] ?? ''}`;
  return e;
}

// the face of a robot, as on the film set: ears for the two dogs, ear pieces for mir1
export function robotFace(id, size = 32) {
  const e = s('svg', { viewBox: '0 0 40 40', width: size, height: size, class: 'face-art', 'data-robot': id, 'aria-hidden': 'true' });
  const ears = { husky1: '<path d="M7 17 9 4.5q6 1 8 8zM33 17 31 4.5q-6 1-8 8z"/>', jackal1: '<path d="M8 17 8.500 1.500q6 2 7.500 11zM32 17 31.500 1.500q-6 2-7.500 11z"/>', mir1: '<path d="M27 12V4" stroke-width="1.8"/><circle cx="27" cy="4" r="2.4"/><rect x="1.500" y="18" width="6" height="11" rx="3"/><rect x="32.500" y="18" width="6" height="11" rx="3"/>' }[id] ?? '';
  e.innerHTML = `<g class="skin">${ears}<rect x="4" y="11" width="32" height="25" rx="10"/></g><rect x="7" y="14" width="26" height="19" rx="7.500" fill="#fbf6ea"/><rect x="9.500" y="16.500" width="21" height="14" rx="5" fill="#0b0e13"/><circle cx="15.600" cy="22.600" r="3.100" fill="#fff"/><circle cx="24.400" cy="22.600" r="3.100" fill="#fff"/><circle cx="16" cy="22.900" r="1.700" fill="#0b0e13"/><circle cx="24" cy="22.900" r="1.700" fill="#0b0e13"/><path d="M18 27.300q2 1.500 4 0" fill="none" stroke="#fff" stroke-width="1.200" stroke-linecap="round"/>`;
  return e;
}
