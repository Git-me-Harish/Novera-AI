import { useCallback, useEffect, useRef, useState } from 'react';
import api from '../services/api';
import { canRecord, startWavRecording, type WavRecording } from './wavRecorder';

/**
 * Voice input. Where the browser can transcribe (Chrome, Edge, Safari), it
 * does so live and nothing reaches Novera's servers. Where it cannot
 * (Firefox; Brave and other browsers without a speech service; networks
 * that block Google's speech service, which Chrome reports as a "network"
 * error), the microphone is recorded instead and the clip is transcribed by
 * the organization's own model when the speaker stops. Either way the text
 * lands in the composer, tidied, for review before sending.
 */

type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((event: { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
};

type RecognitionConstructor = new () => Recognition;

function recognitionClass(): RecognitionConstructor | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

const QUESTION_START = /^(what|who|whom|whose|which|when|where|why|how|is|are|was|were|do|does|did|can|could|should|would|will|shall|may|might|has|have|had)\b/i;

/** Sentence case and spacing; a question mark when the dictation is a question. */
export function tidyTranscript(text: string, finished: boolean): string {
  let out = text.replace(/\s+/g, ' ').replace(/\s+([,.?!;:])/g, '$1').trim();
  if (!out) return out;
  out = out.replace(/(^|[.?!]\s+)([a-z])/g, (_, lead: string, letter: string) => lead + letter.toUpperCase());
  out = out.replace(/\bi\b/g, 'I');
  if (finished && !/[.?!]$/.test(out)) out += QUESTION_START.test(out) ? '?' : '';
  return out;
}

export type DictationError = 'blocked' | 'no-microphone' | 'unavailable' | 'failed';

/** Longest recording sent for transcription. */
export const MAX_RECORDING_SECONDS = 60;
const SERVER_MODE_KEY = 'novera:dictation:record';

function rememberServerMode() {
  try {
    sessionStorage.setItem(SERVER_MODE_KEY, '1');
  } catch {
    /* storage unavailable: retry live next time */
  }
}

function prefersServerMode(): boolean {
  try {
    return sessionStorage.getItem(SERVER_MODE_KEY) === '1';
  } catch {
    return false;
  }
}

function language(): string {
  return document.documentElement.lang || navigator.language || 'en-US';
}

export type DictationState = 'idle' | 'listening' | 'recording' | 'transcribing';

export function useDictation(onText: (text: string) => void, onError?: (error: DictationError) => void) {
  const supported = recognitionClass() !== null || canRecord();
  const [state, setState] = useState<DictationState>('idle');
  const recognition = useRef<Recognition | null>(null);
  const recording = useRef<WavRecording | null>(null);
  const limit = useRef<number | null>(null);
  const base = useRef('');
  const heard = useRef('');
  const switchedToRecording = useRef(false);
  const callbacks = useRef({ onText, onError });
  callbacks.current = { onText, onError };

  const compose = (spoken: string, finished: boolean) => {
    const tidy = tidyTranscript(spoken, finished);
    const prefix = base.current.trimEnd();
    return prefix && tidy ? `${prefix} ${tidy}` : prefix || tidy;
  };

  const finishRecording = useCallback(async () => {
    const current = recording.current;
    if (!current) return;
    recording.current = null;
    if (limit.current) window.clearTimeout(limit.current);
    setState('transcribing');
    try {
      const audio = await current.stop();
      const text = await api.transcribeSpeech(audio, language());
      if (text.trim()) callbacks.current.onText(compose(text, true));
    } catch (error) {
      const status = (error as { response?: { status?: number } })?.response?.status;
      callbacks.current.onError?.(status === 503 ? 'unavailable' : 'failed');
    } finally {
      setState('idle');
    }
  }, []);

  const startRecording = useCallback(async () => {
    if (!canRecord()) {
      callbacks.current.onError?.('unavailable');
      setState('idle');
      return;
    }
    try {
      recording.current = await startWavRecording();
      setState('recording');
      limit.current = window.setTimeout(() => void finishRecording(), MAX_RECORDING_SECONDS * 1000);
    } catch (error) {
      recording.current = null;
      setState('idle');
      const name = (error as { name?: string })?.name;
      callbacks.current.onError?.(name === 'NotAllowedError' || name === 'SecurityError' ? 'blocked' : name === 'NotFoundError' ? 'no-microphone' : 'failed');
    }
  }, [finishRecording]);

  const stop = useCallback(() => {
    if (recording.current) void finishRecording();
    else recognition.current?.stop();
  }, [finishRecording]);

  const start = useCallback((existing: string) => {
    if (recognition.current || recording.current) return;
    base.current = existing;
    heard.current = '';
    switchedToRecording.current = false;
    const Ctor = recognitionClass();
    if (!Ctor || prefersServerMode()) {
      void startRecording();
      return;
    }
    const rec = new Ctor();
    rec.lang = language();
    rec.continuous = true;
    rec.interimResults = true;

    rec.onresult = (event) => {
      let finals = '';
      let interim = '';
      for (let i = 0; i < event.results.length; i += 1) {
        const result = event.results[i];
        if (result.isFinal) finals += `${result[0].transcript} `;
        else interim += `${result[0].transcript} `;
      }
      heard.current = finals;
      callbacks.current.onText(compose(finals + interim, false));
    };
    rec.onerror = (event) => {
      if (event.error === 'network') {
        // The browser's speech service is unreachable: record instead, for
        // the rest of this session, and keep going without asking again.
        rememberServerMode();
        switchedToRecording.current = true;
        return;
      }
      // "no-speech" and "aborted" end quietly; the rest are worth explaining.
      const map: Record<string, DictationError> = {
        'not-allowed': 'blocked',
        'service-not-allowed': 'blocked',
        'audio-capture': 'no-microphone',
      };
      if (event.error !== 'no-speech' && event.error !== 'aborted') callbacks.current.onError?.(map[event.error] ?? 'failed');
    };
    rec.onend = () => {
      recognition.current = null;
      if (switchedToRecording.current) {
        void startRecording();
        return;
      }
      setState('idle');
      // Settle on the confirmed words; if none were confirmed, keep what is shown.
      if (heard.current.trim()) callbacks.current.onText(compose(heard.current, true));
    };

    recognition.current = rec;
    try {
      rec.start();
      setState('listening');
    } catch {
      recognition.current = null;
      void startRecording();
    }
  }, [startRecording]);

  // Release the microphone when the composer goes away.
  useEffect(() => () => {
    recognition.current?.abort();
    recording.current?.cancel();
    if (limit.current) window.clearTimeout(limit.current);
  }, []);

  return {
    supported,
    state,
    /** Microphone open (live or recording). */
    listening: state === 'listening' || state === 'recording',
    transcribing: state === 'transcribing',
    start,
    stop,
  };
}
