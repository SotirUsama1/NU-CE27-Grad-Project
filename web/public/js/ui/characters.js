// The robots as small figures for the page: same colours and same faces as on the map.
import { s } from './dom.js';

const BODY = {
  husky1: `<g class="arm"><path d="M23 26 V13 L36 8" class="bone"/><circle cx="23" cy="13" r="3.2" class="skin"/><circle cx="36" cy="8" r="2.6" class="skin"/><path d="M39 5v6" class="grip"/></g>
    <rect x="8" y="24" width="48" height="19" rx="5" class="skin"/><rect x="8" y="37" width="48" height="6" rx="3" class="shade"/>
    <g class="wheel"><circle cx="16" cy="45" r="8"/><path d="M16 40v10M11 45h10"/></g><g class="wheel"><circle cx="48" cy="45" r="8"/><path d="M48 40v10M43 45h10"/></g>`,
  mir1: `<g class="arm"><path d="M23 27 V14 L36 9" class="bone"/><circle cx="23" cy="14" r="3.2" class="skin"/><circle cx="36" cy="9" r="2.6" class="skin"/><path d="M39 6v6" class="grip"/></g>
    <rect x="6" y="25" width="52" height="25" rx="7" class="skin"/><rect x="6" y="42" width="52" height="8" rx="4" class="white"/><rect x="6" y="40" width="52" height="2.6" class="lamp"/>
    <g class="wheel small"><circle cx="20" cy="50.5" r="2.5"/></g><g class="wheel small"><circle cx="44" cy="50.5" r="2.5"/></g>`,
  jackal1: `<g class="arm"><path d="M25 30 V19 L35 15" class="bone"/><circle cx="25" cy="19" r="2.7" class="skin"/><circle cx="35" cy="15" r="2.2" class="skin"/><path d="M37.5 12.5v5" class="grip"/></g>
    <rect x="13" y="29" width="38" height="16" rx="5" class="skin"/><rect x="13" y="39" width="38" height="6" rx="3" class="shade"/>
    <g class="wheel"><circle cx="19" cy="47" r="6"/><path d="M19 43.5v7M15.5 47h7"/></g><g class="wheel"><circle cx="45" cy="47" r="6"/><path d="M45 43.5v7M41.5 47h7"/></g>`,
};
const FACE_Y = { husky1: 33, mir1: 33, jackal1: 36.5 };
const EYES = {
  open: '<rect x="-7" y="-3.5" width="4" height="7" rx="2" class="eye"/><rect x="3" y="-3.5" width="4" height="7" rx="2" class="eye"/>',
  look: '<rect x="-8" y="-2" width="5.5" height="4" rx="1.5" class="eye"/><rect x="2.5" y="-2" width="5.5" height="4" rx="1.5" class="eye"/>',
  side: '<rect x="-4" y="-3" width="4" height="6" rx="2" class="eye"/><rect x="6" y="-3" width="4" height="6" rx="2" class="eye"/>',
  worry: '<circle cx="-5" cy="1" r="2.3" class="eye"/><circle cx="5" cy="1" r="2.3" class="eye"/><path d="M-8 -2.6l5-1.7M8 -2.6l-5-1.7" class="line"/>',
  off: '<path d="M-7 -2l4 4M-3 -2l-4 4M3 -2l4 4M7 -2l-4 4" class="line"/>',
  happy: '<path d="M-7.5 1.5a2.7 2.7 0 0 1 5.4 0M2.1 1.5a2.7 2.7 0 0 1 5.4 0" class="line"/>',
};
const LOOK = { idle: 'open', drive: 'open', work: 'look', wait: 'side', ask: 'worry', stuck: 'worry', off: 'off', happy: 'happy' };

export function character(id, size = 56) {
  const e = s('svg', { viewBox: '0 0 64 56', width: size, height: size * 56 / 64, class: `bot ${id}`, 'aria-hidden': 'true' });
  e.innerHTML = `<g class="whole">${BODY[id]}<g transform="translate(32 ${FACE_Y[id]})"><rect x="-13" y="-6" width="26" height="12" rx="4" class="screen"/><g class="face"></g></g></g>`;
  e.mood = mood => {
    if (e.dataset.mood === mood) return;
    e.dataset.mood = mood;
    e.querySelector('.face').innerHTML = EYES[LOOK[mood] ?? 'open'];
  };
  e.mood('idle');
  return e;
}
