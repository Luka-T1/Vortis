import { describe, expect, it } from 'vitest';
import { speakableSerbian, takeSentences } from './speech-text';

describe('takeSentences', () => {
  it('releases a short first sentence early and merges later ones to six words', () => {
    const text = 'Evo rezultata. Domet je 27 metara. Visina je 15 metara. Ostatak';
    const first = takeSentences(text, true);
    expect(first.parts[0]).toBe('Evo rezultata.');
    expect(first.parts[1]).toBe('Domet je 27 metara. Visina je 15 metara.');
    expect(text.slice(first.used)).toBe('Ostatak');
  });

  it('keeps decimals and unfinished sentences together', () => {
    const { parts, used } = takeSentences('Brzina je 3.5 metara u sekundi i raste', false);
    expect(parts).toEqual([]);
    expect(used).toBe(0);
  });
});

describe('speakableSerbian', () => {
  it('reads units and symbols aloud', () => {
    expect(speakableSerbian('**Domet:** 27,8 m pri 45° i 20 m/s, 5% više')).toBe(
      'Domet: 27,8 metara pri 45 stepeni i 20 metara u sekundi, 5 posto više',
    );
    expect(speakableSerbian('17 × 23 = 391')).toBe('17 puta 23 jednako 391');
  });
});
