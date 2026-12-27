// What the rules planner reads in a mission: English and Egyptian Arabic words for boxes, places, amounts and order.

const DIGITS = { '٠': 0, '١': 1, '٢': 2, '٣': 3, '٤': 4, '٥': 5, '٦': 6, '٧': 7, '٨': 8, '٩': 9 };

// One spelling for each letter, so the patterns below stay short: no marks, no stretched letters, plain alef/ya/ha.
export function normal(text) {
  return text
    .normalize('NFKC')
    .replace(/[\u064B-\u0652\u0670\u0640]/g, '')
    .replace(/[٠-٩]/g, d => DIGITS[d])
    .replace(/[أإآ]/g, 'ا').replace(/ى/g, 'ي').replace(/ة/g, 'ه')
    .replace(/[’‘]/g, "'")
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();
}

export const LABEL = /(?<![a-z0-9])([a-d])[-_ ]?(\d{3})(?!\d)/g;
export const RACK = /(?:rack|راك|رف)?\s*(?<![a-z0-9])([a-d]\d)[-_ ](\d)(?!\d)/g;
export const LEVEL = /(?:level|المستوي|مستوي|الدور)\s*(\d|الاول|الاولاني|التاني|الثاني|التالت|الثالث|الرابع|one|two|three|four)|\b(ground|first|second|third|fourth)\s+(?:level|shelf)/g;
export const ZONE = /(?:zone|منطقه|زون)\s*([a-d])\b/g;

const LEVELS = {
  الاول: 1, الاولاني: 1, التاني: 2, الثاني: 2, التالت: 3, الثالث: 3, الرابع: 4,
  one: 1, two: 2, three: 3, four: 4, ground: 1, first: 1, second: 2, third: 3, fourth: 4,
};
export const levelOf = m => Number(m[1]) || LEVELS[m[1] ?? m[2]];

export const PLACES = [
  ['dock', /\bdock\b(?!\s+staging)|\bconveyor\b|\btruck\b|\bshipping\b|الدوك|السير|سير الشحن|الشاحنه|التراك|العربيه|الشحن/g],
  ['staging', /\bstaging\b|التجهيز|الستيدجنج/g],
  ['home', /\bhome\b|\bthe start\b|نقطه البدايه|الهوم/g],
];

export const SWAP = /\bswap\b|\bexchange\b|\bswitch\b|\btrade\b|بدل(?!ه)|تبديل/;
export const SLOT = /(?:\b(?:to|in|on|into|at)\s+)?(?:the\s+)?(?:place|spot|slot|position)\s+(?:of|where)\s+(?:box\s+)?|(?:\bwhere\s+(?:box\s+)?)|(?:في\s+)?مكان\s+/g;
export const INSPECT = /\binspect\w*|\bscout\w*|\bcheck(?:s|ed)?\b(?!\s+is)|\blook at\b|افحص|شيك علي|راجع/g;
export const EXCEPT = /\bexcept(?:\s+for)?\b|\bbut not\b|\bapart from\b|\bwithout\b|\bexcluding\b|ماعدا|ما عدا|عدا|باستثناء/;
export const EITHER = /\bor\b|\beither\b|(?:^|\s)او(?=\s)/;
export const ALL = /\ball\b|\bevery\b|\beverything\b|\bclear\b|\bempty\b|كل(?:ه|ها)?(?=\s|$|،|,)|فضي|الصناديق|الصندوقين|الاربعه/;
export const CARRY = /\b(?:take|move|bring|carry|deliver|put|send|get|haul|transport|ship|place|drop|transfer|clear|empty|relocate)\b|ود[يه]|انقل|وصل|حط|شيل|هات|خد|يوصل|فضي/;
export const IN_ORDER = /\bin (?:this |that )?order\b|\bone after (?:the other|another)\b|بالترتيب/;
export const THEN = /\bthen\b|\bafter that\b|\bfollowed by\b|\bafterwards\b|بعده|بعدها|بعدين|(?:^|\s)ثم\s/;
export const ANY_ORDER = /\bany order\b|باي ترتيب/;
export const CORRECTION = /\bno,? wait\b|\bactually\b|\bon second thought\b|لا استني|لا خليها/;
export const SAME_TIME = /\bsame time\b|\bmeanwhile\b|\bin parallel\b|\bat once\b|نفس الوقت/;
export const LEAVE = /\bleave (?:it|them|everything)\b|\bstay(?:s)? (?:where|put|in place)|\bdo nothing\b|سيبه|سيبها|سيب كل|سيب /;
export const KEEP_EMPTY = /\b(?:must|should|has to|needs to)\s+(?:stay|remain|be kept)\s+(?:empty|clear|free)\b|\bkeep\s+zone\s+[a-d]\s+(?:empty|clear)|لازم تفضل فاضيه/;
export const VAGUE = /\bsome\b|\ba few\b|\bseveral\b|\bsomewhere\b|\bover there\b|شويه|مناسب|هناك/;
export const IF = /(?:^|[\s,.])(?:and if|but if|if|in case|ولو|لو|اذا)\s/g;
export const ELSE = /\botherwise\b|\bif not\b|\belse\b|غير كده|والا/;

const NUMBERS = {
  one: 1, two: 2, both: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
  واحد: 1, اتنين: 2, الاتنين: 2, صندوقين: 2, الصندوقين: 2, تلاته: 3, ثلاثه: 3, اربعه: 4, الاربعه: 4, خمسه: 5, سته: 6, سبعه: 7, تمانيه: 8, تسعه: 9, عشره: 10,
};
const NUMBER = /(?<![a-z0-9\u0621-\u064a-])و?(\d{1,2}|one|two|both|three|four|five|six|seven|eight|nine|ten|واحد|الاتنين|اتنين|الصندوقين|صندوقين|تلاته|ثلاثه|الاربعه|اربعه|خمسه|سته|سبعه|تمانيه|تسعه|عشره)(?![a-z0-9\u0621-\u064a-])/g;

// amounts of boxes; the digits of "level 2" are not one
export function amounts(text) {
  const blank = text.replace(LEVEL, m => ' '.repeat(m.length)).replace(RACK, m => ' '.repeat(m.length));
  return [...blank.matchAll(NUMBER)].map(m => ({ at: m.index, n: Number(m[1]) || NUMBERS[m[1]] }));
}

export const boxId = m => `box_${m[1]}_${m[2]}`;
export const labels = text => [...text.matchAll(LABEL)].map(m => ({ at: m.index, end: m.index + m[0].length, id: boxId(m) }));

export function destinations(text) {
  const found = PLACES.flatMap(([id, pattern]) => [...text.matchAll(pattern)].map(m => ({ at: m.index, id })));
  found.push(...[...text.matchAll(ZONE)].map(m => ({ at: m.index, id: `zone_${m[1]}`, zone: true })));
  return found.sort((a, b) => a.at - b.at);
}
