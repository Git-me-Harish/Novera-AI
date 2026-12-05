import { forwardRef, useEffect, useImperativeHandle, useRef, type KeyboardEvent } from 'react';
import { ArrowUp } from 'lucide-react';
import { cn } from '../../ui';

export const MAX_QUERY_CHARS = 2000; // server-side input guardrail

export interface PromptBarHandle {
  focus: () => void;
}

/**
 * Composer: grows with its content up to a cap, Enter sends, Shift+Enter adds
 * a line (IME composition is respected), and the remaining characters are
 * shown only when they matter.
 */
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

  const remaining = MAX_QUERY_CHARS - value.length;
  const canSend = value.trim().length > 0 && remaining >= 0 && !busy;

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (canSend) onSubmit();
    }
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (canSend) onSubmit();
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
        <p id="prompt-hint" className={cn('min-w-0 truncate text-micro', remaining < 0 ? 'text-error' : 'text-ink-muted')}>
          {remaining < 200
            ? remaining < 0 ? `${-remaining} characters over the limit` : `${remaining} characters left`
            : hint ?? 'Enter to send · Shift+Enter for a new line'}
        </p>
        <button
          type="submit"
          disabled={!canSend}
          aria-label="Send message"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-primary text-primary-on transition-opacity hover:opacity-90 disabled:bg-surface-strong disabled:text-ink-muted"
        >
          <ArrowUp className="h-5 w-5" aria-hidden />
        </button>
      </div>
    </form>
  );
});
