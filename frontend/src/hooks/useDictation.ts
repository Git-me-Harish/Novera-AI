import { useCallback, useEffect, useRef, useState } from 'react';

/**
 * Voice input through the browser's speech recognition (Chrome, Edge,
 * Safari). Nothing is sent to Novera's servers or billed: the browser
 * transcribes. While listening, the text updates live; when the speaker
 * stops, the transcript is tidied (sentence case, a question mark on a
 * question) and kept in the composer for review before sending.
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

export type DictationError = 'blocked' | 'no-microphone' | 'network' | 'failed';

export function useDictation(onText: (text: string) => void, onError?: (error: DictationError) => void) {
  const supported = recognitionClass() !== null;
  const [listening, setListening] = useState(false);
  const recognition = useRef<Recognition | null>(null);
  const base = useRef('');
  const heard = useRef('');
  const callbacks = useRef({ onText, onError });
  callbacks.current = { onText, onError };

  const compose = (spoken: string, finished: boolean) => {
    const tidy = tidyTranscript(spoken, finished);
    const prefix = base.current.trimEnd();
    return prefix && tidy ? `${prefix} ${tidy}` : prefix || tidy;
  };

  const stop = useCallback(() => {
    recognition.current?.stop();
  }, []);

  const start = useCallback((existing: string) => {
    const Ctor = recognitionClass();
    if (!Ctor || recognition.current) return;
    const rec = new Ctor();
    rec.lang = document.documentElement.lang || navigator.language || 'en-US';
    rec.continuous = true;
    rec.interimResults = true;
    base.current = existing;
    heard.current = '';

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
      // "no-speech" and "aborted" end quietly; the rest are worth explaining.
      const map: Record<string, DictationError> = {
        'not-allowed': 'blocked',
        'service-not-allowed': 'blocked',
        'audio-capture': 'no-microphone',
        network: 'network',
      };
      if (event.error !== 'no-speech' && event.error !== 'aborted') callbacks.current.onError?.(map[event.error] ?? 'failed');
    };
    rec.onend = () => {
      recognition.current = null;
      setListening(false);
      // Settle on the confirmed words; if none were confirmed, keep what is shown.
      if (heard.current.trim()) callbacks.current.onText(compose(heard.current, true));
    };

    recognition.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      recognition.current = null;
      callbacks.current.onError?.('failed');
    }
  }, []);

  // Stop the microphone when the composer goes away.
  useEffect(() => () => recognition.current?.abort(), []);

  return { supported, listening, start, stop };
}
