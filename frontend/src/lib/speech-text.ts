import { toSpeakableText } from './message-text';

const UNITS: [RegExp, string][] = [
  [/(\d)\s*km\/h\b/g, '$1 kilometara na sat'],
  [/(\d)\s*m\/s²/g, '$1 metara u sekundi na kvadrat'],
  [/(\d)\s*m\/s\b/g, '$1 metara u sekundi'],
  [/(\d)\s*°C\b/g, '$1 stepeni Celzijusa'],
  [/(\d)\s*°/g, '$1 stepeni'],
  [/(\d)\s*%/g, '$1 posto'],
  [/(\d)\s*€/g, '$1 evra'],
  [/€\s*(\d[\d.,]*)/g, '$1 evra'],
  [/(\d)\s*kg\b/g, '$1 kilograma'],
  [/(\d)\s*km\b/g, '$1 kilometara'],
  [/(\d)\s*cm\b/g, '$1 centimetara'],
  [/(\d)\s*mm\b/g, '$1 milimetara'],
  [/(\d)\s*m\b/g, '$1 metara'],
  [/(\d)\s*s\b/g, '$1 sekundi'],
  [/(\d)\s*N\b/g, '$1 njutna'],
  [/(\d)\s*W\b/g, '$1 vati'],
  [/(\d)\s*kW\b/g, '$1 kilovata'],
  [/\s*[×✕]\s*/g, ' puta '],
  [/\s*≈\s*/g, ' približno '],
  [/\s*=\s*/g, ' jednako '],
  [/\s*\+\s*/g, ' plus '],
  [/(\d)\s*\/\s*(\d)/g, '$1 kroz $2'],
  [/\s*→\s*/g, ', '],
  [/\|/g, ', '],
];

export function speakableSerbian(text: string): string {
  let t = toSpeakableText(text);
  for (const [re, out] of UNITS) t = t.replace(re, out);
  return t.replace(/\s{2,}/g, ' ').trim();
}

const BOUNDARY = /([.!?…:;]["”»)]?)\s+|\n+/g;

export function takeSentences(
  text: string,
  first: boolean,
  minWords = 6,
  firstWords = 2,
): { parts: string[]; used: number } {
  const parts: string[] = [];
  let used = 0;
  let pending = '';
  let pendingStart = 0;
  BOUNDARY.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = BOUNDARY.exec(text))) {
    const end = m.index + (m[1]?.length ?? 0);
    const piece = text.slice(pendingStart, end);
    pending = `${pending}${piece}`;
    pendingStart = m.index + m[0].length;
    const words = pending.trim().split(/\s+/).filter(Boolean).length;
    const need = first && parts.length === 0 ? firstWords : minWords;
    if (words >= need) {
      parts.push(pending.trim());
      pending = '';
      used = pendingStart;
    } else {
      pending = `${pending} `;
    }
  }
  return { parts, used };
}
