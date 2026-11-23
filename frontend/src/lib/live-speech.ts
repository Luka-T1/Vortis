export const DEBOUNCE_MS = 450;
const RESTART_MS = 150;
const FATAL = new Set(['not-allowed', 'service-not-allowed', 'network', 'language-not-supported', 'audio-capture']);

export class TranscriptDebouncer {
  private parts: string[] = [];
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(
    private readonly emit: (text: string) => void,
    private readonly delay = DEBOUNCE_MS,
  ) {}

  final(text: string): void {
    const t = text.trim();
    if (!t) return;
    this.parts.push(t);
    if (/[.!?]$/.test(t)) this.flush();
    else this.schedule();
  }

  interim(text: string): void {
    if (text.trim() && this.timer) this.schedule();
  }

  flush(): void {
    this.clear();
    const text = this.parts.join(' ').replace(/\s+/g, ' ').trim();
    this.parts = [];
    if (text) this.emit(text);
  }

  reset(): void {
    this.clear();
    this.parts = [];
  }

  get pending(): string {
    return this.parts.join(' ');
  }

  private schedule(): void {
    this.clear();
    this.timer = setTimeout(() => this.flush(), this.delay);
  }

  private clear(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }
}

interface RecognitionResult {
  isFinal: boolean;
  0: { transcript: string };
}

interface RecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((ev: { resultIndex: number; results: ArrayLike<RecognitionResult> }) => void) | null;
  onerror: ((ev: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  abort(): void;
}

type RecognitionCtor = new () => RecognitionLike;

export function recognitionClass(): RecognitionCtor | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export interface LiveOptions {
  lang?: string;
  onInterim: (text: string) => void;
  onUtterance: (text: string) => void;
  onFatal: (error: string) => void;
}

export class LiveRecognizer {
  private rec: RecognitionLike | null = null;
  private active = false;
  private paused = false;
  private restart: ReturnType<typeof setTimeout> | null = null;
  private readonly debouncer: TranscriptDebouncer;

  constructor(
    private readonly opts: LiveOptions,
    private readonly Ctor: RecognitionCtor | null = recognitionClass(),
  ) {
    this.debouncer = new TranscriptDebouncer((text) => {
      opts.onInterim('');
      opts.onUtterance(text);
    });
  }

  get supported(): boolean {
    return this.Ctor !== null;
  }

  start(): boolean {
    if (!this.Ctor) return false;
    this.active = true;
    this.open();
    return true;
  }

  stop(): void {
    this.active = false;
    this.close();
    this.debouncer.reset();
  }

  setPaused(paused: boolean): void {
    if (paused === this.paused) return;
    this.paused = paused;
    if (paused) {
      this.close();
      this.debouncer.reset();
      this.opts.onInterim('');
    } else if (this.active) this.open();
  }

  private open(): void {
    if (this.rec || this.paused || !this.Ctor) return;
    const rec = new this.Ctor();
    rec.lang = this.opts.lang ?? 'sr-RS';
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.onresult = (ev) => {
      let interim = '';
      for (let i = ev.resultIndex; i < ev.results.length; i += 1) {
        const r = ev.results[i];
        if (r.isFinal) this.debouncer.final(r[0].transcript);
        else interim += r[0].transcript;
      }
      this.debouncer.interim(interim);
      const shown = `${this.debouncer.pending} ${interim}`.trim();
      if (shown) this.opts.onInterim(shown);
    };
    rec.onerror = (ev) => {
      if (FATAL.has(ev.error)) {
        this.active = false;
        this.close();
        this.opts.onFatal(ev.error);
      }
    };
    rec.onend = () => {
      if (this.rec !== rec) return;
      this.rec = null;
      if (this.active && !this.paused) {
        this.restart = setTimeout(() => this.open(), RESTART_MS);
      }
    };
    this.rec = rec;
    try {
      rec.start();
    } catch {
      this.rec = null;
    }
  }

  private close(): void {
    if (this.restart) clearTimeout(this.restart);
    this.restart = null;
    const rec = this.rec;
    this.rec = null;
    if (!rec) return;
    rec.onresult = null;
    rec.onerror = null;
    rec.onend = null;
    try {
      rec.abort();
    } catch {}
  }
}
