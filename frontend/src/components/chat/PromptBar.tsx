import { forwardRef, useEffect, useImperativeHandle, useRef, type KeyboardEvent } from 'react';
import { ArrowUp, Mic, Square } from 'lucide-react';
import { cn } from '../../ui';
import { useDictation, type DictationError } from '../../hooks/useDictation';
import { toast } from '../../utils/toast';

export const MAX_QUERY_CHARS = 2000; // server-side input guardrail

export interface PromptBarHandle {
  focus: () => void;
}

/**
 * Composer: grows with its content up to a cap, Enter sends, Shift+Enter adds
 * a line (IME composition is respected), and the remaining characters are
 * shown only when they matter. A microphone button dictates into the
 * composer where the browser supports speech recognition; the words stay
 * editable and are sent only when the user sends them.
 */

const DICTATION_ERRORS: Record<DictationError, string> = {
  blocked: 'Microphone access is blocked. Allow it in your browser’s site settings to use voice input.',
  'no-microphone': 'No microphone was found.',
  network: 'Voice input needs an internet connection.',
  failed: 'Voice input stopped unexpectedly. Please try again.',
};
export const PromptBar = forwardRef<PromptBarHandle, {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  busy?: boolean;
  placeholder?: string;
  hint?: string;
}>(function PromptBar({ value, onChange, onSubmit, busy, placeholder = 'Ask about your documents…', hint }, ref) {
  const textarea = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(ref, () => ({ focus: () => textarea.current?.focus() }));

  useEffect(() => {
    const el = textarea.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`;
  }, [value]);

  const dictation = useDictation(onChange, (error) => toast.error(DICTATION_ERRORS[error]));
  const remaining = MAX_QUERY_CHARS - value.length;
  const canSend = value.trim().length > 0 && remaining >= 0 && !busy;

  const submit = () => {
    if (!canSend) return;
    dictation.stop();
    onSubmit();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Escape' && dictation.listening) {
      event.preventDefault();
      dictation.stop();
    } else if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };

  const toggleDictation = () => {
    if (dictation.listening) dictation.stop();
    else dictation.start(value);
    textarea.current?.focus();
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
      className="rounded-lg border border-control bg-canvas transition-colors focus-within:border-ink"
    >
      <label htmlFor="prompt" className="sr-only">Message</label>
      <textarea
        id="prompt"
        ref={textarea}
        rows={1}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        maxLength={MAX_QUERY_CHARS + 200}
        aria-describedby="prompt-hint"
        className="block w-full resize-none bg-transparent px-4 pt-3.5 text-body text-ink focus:outline-none sm:px-5 sm:pt-4"
      />
      <div className="flex items-center justify-between gap-3 pb-2.5 pl-4 pr-2.5 pt-1 sm:pl-5">
        <p id="prompt-hint" aria-live="polite" className={cn('min-w-0 truncate text-micro', remaining < 0 ? 'text-error' : 'text-ink-muted')}>
          {dictation.listening
            ? 'Listening… speak your question, then press stop or Esc'
            : remaining < 200
            ? remaining < 0 ? `${-remaining} characters over the limit` : `${remaining} characters left`
            : hint ?? 'Enter to send · Shift+Enter for a new line'}
        </p>
        <div className="flex shrink-0 items-center gap-1.5">
          {dictation.supported && (
            <button
              type="button"
              onClick={toggleDictation}
              aria-pressed={dictation.listening}
              aria-label={dictation.listening ? 'Stop voice input' : 'Voice input'}
              title={dictation.listening ? 'Stop voice input' : 'Voice input'}
              className={cn(
                'relative flex h-10 w-10 items-center justify-center rounded-full transition-colors',
                dictation.listening ? 'bg-error-wash text-error' : 'text-ink-muted hover:bg-surface hover:text-ink',
              )}
            >
              {dictation.listening && <span aria-hidden className="absolute inset-0 animate-pulse rounded-full border-2 border-error" />}
              {dictation.listening ? <Square className="h-4 w-4 fill-current" aria-hidden /> : <Mic className="h-5 w-5" aria-hidden />}
            </button>
          )}
          <button
            type="submit"
            disabled={!canSend}
            aria-label="Send message"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-primary text-primary-on transition-opacity hover:opacity-90 disabled:bg-surface-strong disabled:text-ink-muted"
          >
            <ArrowUp className="h-5 w-5" aria-hidden />
          </button>
        </div>
      </div>
    </form>
  );
});
