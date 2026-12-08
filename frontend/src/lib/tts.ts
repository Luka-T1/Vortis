import { create } from 'zustand';
import { synthesizeSpeech, fetchTtsHealth } from './api';
import { toSpeakableText } from './message-text';
import { speakableSerbian, takeSentences } from './speech-text';

export type TtsState = 'idle' | 'loading' | 'speaking';

interface TtsStore {
  state: TtsState;
  speakingId: string | null;
  error: string | null;
  errorId: string | null;
  available: boolean | null;
  autoSpokenId: string | null;
  speak: (id: string, text: string) => Promise<void>;
  stop: () => void;
  ensureHealth: () => Promise<void>;
  markAutoSpoken: (id: string) => void;
  begin: (id: string) => void;
  feed: (text: string) => void;
  end: () => void;
}

interface Stream {
  id: string;
  mine: number;
  text: string;
  used: number;
  ended: boolean;
  lang: 'sr' | 'en' | null;
  engine: 'server' | 'browser' | 'none' | null;
  queue: { text: string; audio?: Promise<Blob> }[];
  playing: boolean;
}

let stream: Stream | null = null;

let audio: HTMLAudioElement | null = null;
let objectUrl: string | null = null;
let controller: AbortController | null = null;
let token = 0;
let healthProbe: Promise<void> | null = null;
let browserUtterance: SpeechSynthesisUtterance | null = null;

const SERBIAN_WORDS = new Set([
  'je', 'da', 'ne', 'sam', 'si', 'smo', 'su', 'i', 'u', 'na', 'za', 'od', 'sa', 'se', 'to', 'ovo', 'kako',
  'sta', 'što', 'šta', 'koji', 'koja', 'koje', 'ali', 'ili', 'jer', 'ima', 'nema', 'može', 'mogu', 'evo',
  'jednako', 'puta', 'treba', 'hvala', 'molim', 'gotovo', 'urađeno',
]);
const ENGLISH_WORDS = new Set([
  'the', 'is', 'are', 'and', 'of', 'to', 'in', 'it', 'you', 'that', 'for', 'with', 'this', 'what', 'can',
  'i', 'be', 'on', 'not', 'have', 'done', 'here',
]);

export function guessLanguage(text: string): 'sr' | 'en' {
  if (/[čćšžđ\u0400-\u04ff]/i.test(text)) return 'sr';
  let sr = 0;
  let en = 0;
  for (const word of text.toLowerCase().match(/\p{L}+/gu) ?? []) {
    if (SERBIAN_WORDS.has(word)) sr++;
    if (ENGLISH_WORDS.has(word)) en++;
  }
  return sr > en ? 'sr' : 'en';
}

const VOICE_LANGS: Record<'sr' | 'en', string[]> = {
  sr: ['sr', 'hr', 'bs', 'sh'],
  en: ['en'],
};

function browserSynth(): SpeechSynthesis | null {
  return typeof window !== 'undefined' && 'speechSynthesis' in window ? window.speechSynthesis : null;
}

export function pickBrowserVoice(lang: 'sr' | 'en', voices?: SpeechSynthesisVoice[]): SpeechSynthesisVoice | null {
  const list = voices ?? browserSynth()?.getVoices() ?? [];
  const prefixes = VOICE_LANGS[lang];
  const matching = list.filter((v) => prefixes.some((p) => v.lang.toLowerCase().startsWith(p)));
  if (!matching.length) return null;
  const score = (v: SpeechSynthesisVoice) =>
    (v.lang.toLowerCase().startsWith(prefixes[0]) ? 4 : 0) +
    (/natural|neural|online/i.test(v.name) ? 2 : 0) +
    (/latin/i.test(v.name) ? 1 : 0);
  return [...matching].sort((a, b) => score(b) - score(a))[0];
}

browserSynth()?.getVoices();

export const NO_SERBIAN_VOICE =
  'No Serbian voice: Piper is not running on the server and this browser has no Serbian voice (Microsoft Edge has one).';

function preferBrowser(voice: SpeechSynthesisVoice): boolean {
  return /natural|neural|online/i.test(voice.name);
}

export function shouldAutoplayFinishedReply(
  previousStreamingConversationId: string | null,
  activeId: string | null,
  streamIsActive: boolean,
  lastMessage: { id: string; role: string } | undefined,
  autoSpokenId: string | null,
): boolean {
  return previousStreamingConversationId !== null
    && previousStreamingConversationId === activeId
    && !streamIsActive
    && lastMessage !== undefined
    && lastMessage.role === 'assistant'
    && lastMessage.id !== autoSpokenId;
}

function teardown(): void {
  stream = null;
  if (browserUtterance) {
    browserUtterance.onend = null;
    browserUtterance.onerror = null;
    browserUtterance = null;
    browserSynth()?.cancel();
  }
  if (audio) {
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
    audio.src = '';
    audio = null;
  }
  if (objectUrl) {
    URL.revokeObjectURL(objectUrl);
    objectUrl = null;
  }
  if (controller) {
    controller.abort();
    controller = null;
  }
}

export const useTtsStore = create<TtsStore>((set, get) => ({
  state: 'idle',
  speakingId: null,
  error: null,
  errorId: null,
  available: null,
  autoSpokenId: null,

  ensureHealth: () => {
    if (healthProbe) return healthProbe;
    healthProbe = fetchTtsHealth()
      .then((health) => {
        set({ available: health.available });
        if (!health.available) healthProbe = null;
      })
      .catch(() => {
        set({ available: false });
        healthProbe = null;
      });
    return healthProbe;
  },

  markAutoSpoken: (id: string) => set({ autoSpokenId: id }),

  speak: async (id: string, text: string) => {
    const trimmed = toSpeakableText(text);
    if (!trimmed) return;

    token += 1;
    const mine = token;
    teardown();
    set({ state: 'loading', speakingId: id, error: null, errorId: null });

    const lang = guessLanguage(trimmed);
    const synth = browserSynth();
    const voice = synth ? pickBrowserVoice(lang) : null;
    const serverReady = get().available === true;
    if (lang === 'sr' && !voice && !serverReady) {
      set({ state: 'idle', speakingId: null, error: NO_SERBIAN_VOICE, errorId: id });
      return;
    }
    if (synth && (voice ? !serverReady || lang !== 'sr' || preferBrowser(voice) : !serverReady)) {
      const u = new SpeechSynthesisUtterance(trimmed);
      if (voice) {
        u.voice = voice;
        u.lang = voice.lang;
      } else {
        u.lang = lang === 'sr' ? 'sr-Latn-RS' : 'en-US';
      }
      browserUtterance = u;
      u.onend = () => {
        if (mine !== token) return;
        browserUtterance = null;
        set({ state: 'idle', speakingId: null });
      };
      u.onerror = (ev) => {
        if (mine !== token) return;
        browserUtterance = null;
        const interrupted = ev.error === 'interrupted' || ev.error === 'canceled';
        set({ state: 'idle', speakingId: null, error: interrupted ? null : 'Playback failed', errorId: interrupted ? null : id });
      };
      set({ state: 'speaking', speakingId: id });
      synth.speak(u);
      return;
    }

    const ac = new AbortController();
    controller = ac;

    try {
      const blob = await synthesizeSpeech(trimmed, { signal: ac.signal });
      if (mine !== token) return;

      const url = URL.createObjectURL(blob);
      objectUrl = url;
      const el = new Audio(url);
      audio = el;

      el.onended = () => {
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null });
      };
      el.onerror = () => {
        if (mine !== token) return;
        teardown();
        set({ state: 'idle', speakingId: null, error: 'Playback failed', errorId: id });
      };

      await el.play();
      if (mine === token) set({ state: 'speaking', speakingId: id });
    } catch (err) {
      if (mine !== token) return;
      if (err instanceof DOMException && err.name === 'AbortError') return;
      teardown();
      set({
        state: 'idle',
        speakingId: null,
        error: err instanceof Error ? err.message : 'Speech synthesis failed',
        errorId: id,
      });
    }
  },

  begin: (id: string) => {
    token += 1;
    teardown();
    stream = { id, mine: token, text: '', used: 0, ended: false, lang: null, engine: null, queue: [], playing: false };
    set({ state: 'loading', speakingId: id, error: null, errorId: null });
  },

  feed: (text: string) => {
    const s = stream;
    if (!s || s.ended) return;
    s.text = text;
    const { parts, used } = takeSentences(text.slice(s.used), s.used === 0);
    if (!parts.length) return;
    s.used += used;
    for (const part of parts) enqueue(s, part);
  },

  end: () => {
    const s = stream;
    if (!s) return;
    s.ended = true;
    const rest = s.text.slice(s.used).trim();
    s.used = s.text.length;
    if (rest) enqueue(s, rest);
    if (!s.queue.length && !s.playing) finishStream(s);
  },

  stop: () => {
    token += 1;
    teardown();
    set({ state: 'idle', speakingId: null, error: null, errorId: null });
  },
}));

function chooseEngine(s: Stream, sample: string): void {
  s.lang = guessLanguage(sample);
  const serverReady = useTtsStore.getState().available === true;
  const synth = browserSynth();
  const voice = synth ? pickBrowserVoice(s.lang) : null;
  if (serverReady && !(voice && preferBrowser(voice))) s.engine = 'server';
  else if (voice) s.engine = 'browser';
  else if (serverReady) s.engine = 'server';
  else if (synth && s.lang === 'en') s.engine = 'browser';
  else {
    s.engine = 'none';
    useTtsStore.setState({ error: s.lang === 'sr' ? NO_SERBIAN_VOICE : 'No voice available for speech.', errorId: s.id });
  }
}

function enqueue(s: Stream, raw: string): void {
  if (s.mine !== token) return;
  if (!s.engine) chooseEngine(s, raw);
  const text = s.lang === 'sr' ? speakableSerbian(raw) : toSpeakableText(raw);
  if (!text || s.engine === 'none') {
    if (s.ended && !s.queue.length && !s.playing) finishStream(s);
    return;
  }
  const item: { text: string; audio?: Promise<Blob> } = { text };
  if (s.engine === 'server') {
    if (!controller) controller = new AbortController();
    item.audio = synthesizeSpeech(text, { signal: controller.signal });
    item.audio.catch(() => {});
  }
  s.queue.push(item);
  if (!s.playing) void playNext(s);
}

function finishStream(s: Stream): void {
  if (s.mine !== token) return;
  stream = null;
  useTtsStore.setState((st) => ({ state: 'idle', speakingId: null, error: st.errorId === s.id ? st.error : null }));
}

async function playNext(s: Stream): Promise<void> {
  if (s.mine !== token) return;
  const item = s.queue.shift();
  if (!item) {
    s.playing = false;
    if (s.ended) finishStream(s);
    return;
  }
  s.playing = true;
  const done = () => {
    if (s.mine !== token) return;
    void playNext(s);
  };
  if (s.engine === 'browser') {
    const synth = browserSynth();
    const voice = s.lang ? pickBrowserVoice(s.lang) : null;
    if (!synth) return done();
    const u = new SpeechSynthesisUtterance(item.text);
    if (voice) {
      u.voice = voice;
      u.lang = voice.lang;
    } else u.lang = s.lang === 'sr' ? 'sr-Latn-RS' : 'en-US';
    u.rate = 1.05;
    browserUtterance = u;
    u.onend = done;
    u.onerror = done;
    useTtsStore.setState({ state: 'speaking' });
    synth.speak(u);
    return;
  }
  try {
    const blob = await item.audio!;
    if (s.mine !== token) return;
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = URL.createObjectURL(blob);
    const el = new Audio(objectUrl);
    audio = el;
    el.onended = done;
    el.onerror = done;
    await el.play();
    if (s.mine === token) useTtsStore.setState({ state: 'speaking' });
  } catch (err) {
    if (s.mine !== token) return;
    if (err instanceof DOMException && err.name === 'AbortError') return;
    useTtsStore.setState({ error: err instanceof Error ? err.message : 'Speech synthesis failed', errorId: s.id });
    done();
  }
}

export function __resetTtsForTests(): void {
  teardown();
  token = 0;
  healthProbe = null;
  useTtsStore.setState({
    state: 'idle',
    speakingId: null,
    error: null,
    errorId: null,
    available: null,
    autoSpokenId: null,
  });
}
