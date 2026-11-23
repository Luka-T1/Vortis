import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LiveRecognizer, TranscriptDebouncer } from './live-speech';

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe('TranscriptDebouncer', () => {
  it('joins finals spoken within the pause and flushes at once on a full stop', () => {
    const out: string[] = [];
    const d = new TranscriptDebouncer((t) => out.push(t));
    d.final('Jarvis simuliraj');
    vi.advanceTimersByTime(300);
    d.interim('kosi');
    vi.advanceTimersByTime(300);
    d.final('kosi hitac');
    expect(out).toEqual([]);
    vi.advanceTimersByTime(450);
    expect(out).toEqual(['Jarvis simuliraj kosi hitac']);
    d.final('Koliko je sati?');
    expect(out[1]).toBe('Koliko je sati?');
  });
});

class FakeRecognition {
  static last: FakeRecognition | null = null;
  static count = 0;
  lang = '';
  continuous = false;
  interimResults = false;
  maxAlternatives = 1;
  onresult: ((ev: unknown) => void) | null = null;
  onerror: ((ev: { error: string }) => void) | null = null;
  onend: (() => void) | null = null;
  started = false;
  aborted = false;
  constructor() {
    FakeRecognition.last = this;
    FakeRecognition.count += 1;
  }
  start() {
    this.started = true;
  }
  abort() {
    this.aborted = true;
  }
  say(text: string, isFinal: boolean) {
    this.onresult?.({ resultIndex: 0, results: [{ isFinal, 0: { transcript: text } }] });
  }
}

describe('LiveRecognizer', () => {
  it('shows words while speaking, sends the utterance after a short pause and restarts', () => {
    FakeRecognition.count = 0;
    const interim: string[] = [];
    const sent: string[] = [];
    const fatal: string[] = [];
    const rec = new LiveRecognizer(
      { onInterim: (t) => interim.push(t), onUtterance: (t) => sent.push(t), onFatal: (e) => fatal.push(e) },
      FakeRecognition as never,
    );
    expect(rec.start()).toBe(true);
    const first = FakeRecognition.last!;
    expect(first.lang).toBe('sr-RS');
    first.say('Jarvis koliko', false);
    expect(interim[interim.length - 1]).toBe('Jarvis koliko');
    first.say('Jarvis koliko je 17 puta 23', true);
    vi.advanceTimersByTime(450);
    expect(sent).toEqual(['Jarvis koliko je 17 puta 23']);

    first.onend?.();
    vi.advanceTimersByTime(200);
    expect(FakeRecognition.count).toBe(2);

    rec.setPaused(true);
    expect(FakeRecognition.last!.aborted).toBe(true);
    rec.setPaused(false);
    expect(FakeRecognition.count).toBe(3);

    FakeRecognition.last!.onerror?.({ error: 'network' });
    expect(fatal).toEqual(['network']);
  });

  it('reports unsupported browsers so Whisper stays in charge', () => {
    const rec = new LiveRecognizer({ onInterim: () => {}, onUtterance: () => {}, onFatal: () => {} }, null);
    expect(rec.supported).toBe(false);
    expect(rec.start()).toBe(false);
  });
});
