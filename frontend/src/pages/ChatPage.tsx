import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowRight,
  BarChart3,
  Download,
  FileDown,
  ListChecks,
  MoreHorizontal,
  Pencil,
  Pin,
  PinOff,
  RotateCcw,
  Trash2,
  Upload,
} from 'lucide-react';
import api, { errorMessage, type ChatMessage, type ChatResponse } from '../services/api';
import MessageBubble from '../components/chat/MessageBubble';
import { PromptBar, type PromptBarHandle } from '../components/chat/PromptBar';
import AnalyticsModal from '../components/chat/AnalyticsModal';
import { LiveOrb } from '../components/brand/LiveOrb';
import SelectiveExportModal from '../components/chat/SelectiveExportModal';
import { useConversation } from '../contexts/ConversationContext';
import { useAuth } from '../contexts/AuthContext';
import { useAppearance } from '../contexts/AppearanceContext';
import { Button, IconButton, Input, Menu, Modal, MonoLabel, Skeleton, WorkingIndicator, cn } from '../ui';
import { toast } from '../utils/toast';

interface Meta {
  title: string;
  isPinned: boolean;
  hasMoreBefore: boolean;
  oldestSequence: number | null;
}

const EMPTY_META: Meta = { title: '', isPinned: false, hasMoreBefore: false, oldestSequence: null };

function toChatMessages(messages: { role: string; content: string; timestamp: string; metadata: any }[]): ChatMessage[] {
  return messages
    .filter((m) => m.role === 'user' || m.role === 'assistant')
    .map((m) => ({ role: m.role as 'user' | 'assistant', content: m.content, timestamp: m.timestamp, metadata: m.metadata }));
}

const FOLLOW_UP_FINISH = new Set(['stop', 'length', 'semantic_cache']);

/** Mirrors the server: verified answers from the documents get follow-ups. */
function wantsFollowUps(metadata?: ChatMessage['metadata']): boolean {
  if (!metadata || metadata.error || metadata.withheld) return false;
  if (!FOLLOW_UP_FINISH.has(metadata.finish_reason ?? '')) return false;
  const verdict = metadata.grounding?.verdict;
  return !verdict || verdict === 'grounded' || verdict === 'repaired';
}

export default function ChatPage() {
  const { conversationId } = useParams();
  const navigate = useNavigate();
  const { isAdmin } = useAuth();
  const { brand } = useAppearance();
  const { setCurrentConversationId, refreshRecent } = useConversation();

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [meta, setMeta] = useState<Meta>(EMPTY_META);
  const [input, setInput] = useState('');
  const [busySince, setBusySince] = useState<number | null>(null);
  const [failedQuery, setFailedQuery] = useState<string | null>(null);
  // Follow-ups for the latest answer: null while they are being written.
  const [suggestions, setSuggestions] = useState<string[] | null>([]);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  // null while loading; false when the library has no searchable document.
  const [starters, setStarters] = useState<string[] | false | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [renameValue, setRenameValue] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [showAnalytics, setShowAnalytics] = useState(false);
  const [showSelectiveExport, setShowSelectiveExport] = useState(false);

  const prompt = useRef<PromptBarHandle>(null);
  const bottom = useRef<HTMLDivElement>(null);
  // The id the current view belongs to; ignores late responses after navigation.
  const activeId = useRef<string | null>(conversationId ?? null);
  // Set when this page creates a conversation, so the URL change that
  // follows does not reload what is already on screen.
  const justCreated = useRef<string | null>(null);
  const busy = busySince !== null;

  useEffect(() => {
    setCurrentConversationId(conversationId ?? null);
    return () => setCurrentConversationId(null);
  }, [conversationId, setCurrentConversationId]);

  // Load the conversation from the URL (or reset for a new chat).
  useEffect(() => {
    activeId.current = conversationId ?? null;
    // This page just created the conversation: the answer, its follow-up
    // suggestions and any error are already on screen, so keep them.
    if (conversationId && justCreated.current === conversationId) {
      justCreated.current = null;
      return;
    }
    setSuggestions([]);
    setFailedQuery(null);
    if (!conversationId) {
      setMessages([]);
      setMeta(EMPTY_META);
      return;
    }
    let cancelled = false;
    setLoadingConversation(true);
    api.getConversation(conversationId, { limit: 100 })
      .then((conversation) => {
        if (cancelled) return;
        const loaded = toChatMessages(conversation.messages);
        setMessages(loaded);
        loadFollowUps(conversationId, loaded[loaded.length - 1]);
        setMeta({
          title: conversation.title,
          isPinned: conversation.is_pinned,
          hasMoreBefore: conversation.has_more_before,
          oldestSequence: conversation.messages[0]?.sequence ?? null,
        });
      })
      .catch(() => {
        if (cancelled) return;
        toast.error('That conversation is not available');
        navigate('/chat', { replace: true });
      })
      .finally(() => !cancelled && setLoadingConversation(false));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId]);

  // Starter questions are written from passages of this organization's own
  // documents. The same call says whether there are any documents at all
  // (members cannot list the library), which decides the upload prompt.
  useEffect(() => {
    if (conversationId || starters !== null) return;
    api.getStarterQuestions()
      .then((result) => setStarters(result.has_documents ? result.questions : false))
      .catch(() => setStarters([]));
  }, [conversationId, starters]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages.length, busy]);

  const loadEarlier = async () => {
    if (!conversationId || meta.oldestSequence == null) return;
    setLoadingEarlier(true);
    try {
      const page = await api.getConversation(conversationId, { before: meta.oldestSequence, limit: 100 });
      setMessages((current) => [...toChatMessages(page.messages), ...current]);
      setMeta((m) => ({ ...m, hasMoreBefore: page.has_more_before, oldestSequence: page.messages[0]?.sequence ?? m.oldestSequence }));
    } catch (error) {
      toast.error(errorMessage(error, 'Could not load earlier messages'));
    } finally {
      setLoadingEarlier(false);
    }
  };

  // Follow-ups are written after the answer is on screen, so they never
  // delay it; only verified document answers get them.
  const loadFollowUps = useCallback((id: string, last?: ChatMessage) => {
    if (!last || last.role !== 'assistant' || !wantsFollowUps(last.metadata)) return setSuggestions([]);
    const stored = last.metadata?.follow_ups;
    if (Array.isArray(stored)) return setSuggestions(stored);
    setSuggestions(null);
    api.getFollowUps(id)
      .then((questions) => activeId.current === id && setSuggestions(questions))
      .catch(() => activeId.current === id && setSuggestions([]));
  }, []);

  const send = useCallback(async (text?: string) => {
    const query = (text ?? input).trim();
    if (!query || busySince !== null) return;
    const startedFor = activeId.current;
    setMessages((current) => [...current, { role: 'user', content: query, timestamp: new Date().toISOString() }]);
    setInput('');
    setSuggestions([]);
    setFailedQuery(null);
    setBusySince(Date.now());
    try {
      const response: ChatResponse = await api.sendChatMessage({ query, conversation_id: startedFor });
      if (activeId.current !== startedFor) return; // user navigated away mid-answer
      if (!startedFor) {
        activeId.current = response.conversation_id;
        justCreated.current = response.conversation_id;
        setMeta((m) => ({ ...m, title: query.slice(0, 60) }));
        navigate(`/chat/${response.conversation_id}`, { replace: true });
      }
      setMessages((current) => [
        ...current,
        {
          role: 'assistant',
          content: response.answer,
          timestamp: new Date().toISOString(),
          metadata: {
            sources: response.sources,
            confidence: response.confidence,
            citations: response.citations,
            grounding: response.grounding ?? null,
            finish_reason: response.metadata?.finish_reason ?? null,
          },
        },
      ]);
      // An outage notice offers a retry instead of follow-up questions.
      if (response.metadata?.finish_reason === 'provider_unavailable') setFailedQuery(query);
      else loadFollowUps(response.conversation_id, {
        role: 'assistant',
        content: response.answer,
        timestamp: '',
        metadata: { finish_reason: response.metadata?.finish_reason ?? null, grounding: response.grounding ?? null },
      });
      refreshRecent();
      // The generated title arrives a few seconds later.
      if (!startedFor) window.setTimeout(refreshRecent, 4000);
    } catch (error) {
      if (activeId.current !== startedFor) return;
      setFailedQuery(query);
      setMessages((current) => [
        ...current,
        {
          role: 'assistant',
          content: errorMessage(error, 'The answer could not be generated. Please try again.'),
          timestamp: new Date().toISOString(),
          metadata: { error: true },
        },
      ]);
    } finally {
      setBusySince(null);
      prompt.current?.focus();
    }
  }, [busySince, input, navigate, refreshRecent]);

  const retry = () => {
    if (!failedQuery) return;
    // Drop the failed exchange, then resend the same question.
    setMessages((current) => current.slice(0, -2));
    send(failedQuery);
  };

  const updateConversation = async (patch: { title?: string; is_pinned?: boolean }) => {
    if (!conversationId) return;
    try {
      const updated = await api.updateConversation(conversationId, patch);
      setMeta((m) => ({ ...m, title: updated.title, isPinned: updated.is_pinned }));
      refreshRecent();
    } catch (error) {
      toast.error(errorMessage(error, 'Could not update the conversation'));
    }
  };

  const deleteConversation = async () => {
    if (!conversationId) return;
    setConfirmDelete(false);
    try {
      await api.deleteConversation(conversationId);
      refreshRecent();
      const id = conversationId;
      toast.withAction('Conversation moved to Recently deleted', {
        label: 'Undo',
        onClick: async () => {
          await api.restoreConversation(id);
          refreshRecent();
          navigate(`/chat/${id}`);
        },
      });
      navigate('/chat');
    } catch (error) {
      toast.error(errorMessage(error, 'Could not delete the conversation'));
    }
  };

  const download = async (format: 'markdown' | 'pdf') => {
    if (!conversationId) return;
    try {
      await api.downloadConversation(conversationId, format);
    } catch (error) {
      toast.error(errorMessage(error, 'Export failed'));
    }
  };

  const lastIsAnswer = messages.length > 0 && messages[messages.length - 1].role === 'assistant';

  return (
    <div className="flex h-full flex-col">
      {conversationId && (
        <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-canvas px-4 lg:h-16 lg:px-8">
          {renaming ? (
            <form
              className="flex min-w-0 flex-1 items-center gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                setRenaming(false);
                if (renameValue.trim() && renameValue.trim() !== meta.title) updateConversation({ title: renameValue.trim() });
              }}
            >
              <Input
                autoFocus
                value={renameValue}
                maxLength={200}
                onChange={(event) => setRenameValue(event.target.value)}
                onKeyDown={(event) => event.key === 'Escape' && setRenaming(false)}
                aria-label="Conversation title"
                className="h-9 min-h-0"
              />
              <Button type="submit" size="sm">Save</Button>
              <Button size="sm" variant="ghost" onClick={() => setRenaming(false)}>Cancel</Button>
            </form>
          ) : (
            <h1 className="flex min-w-0 items-center gap-2 text-body font-medium text-ink">
              {meta.isPinned && <Pin className="h-4 w-4 shrink-0 text-ink-muted" aria-label="Pinned" />}
              <span className="truncate">{meta.title || 'Conversation'}</span>
            </h1>
          )}
          {!renaming && (
            <Menu
              label="Conversation actions"
              items={[
                { label: 'Rename', icon: <Pencil className="h-4 w-4" />, onSelect: () => { setRenameValue(meta.title); setRenaming(true); } },
                meta.isPinned
                  ? { label: 'Unpin', icon: <PinOff className="h-4 w-4" />, onSelect: () => updateConversation({ is_pinned: false }) }
                  : { label: 'Pin', icon: <Pin className="h-4 w-4" />, onSelect: () => updateConversation({ is_pinned: true }) },
                { label: 'Export as Markdown', icon: <Download className="h-4 w-4" />, onSelect: () => download('markdown'), separated: true },
                { label: 'Export as PDF', icon: <FileDown className="h-4 w-4" />, onSelect: () => download('pdf') },
                { label: 'Export selected messages…', icon: <ListChecks className="h-4 w-4" />, onSelect: () => setShowSelectiveExport(true) },
                { label: 'Usage for this conversation', icon: <BarChart3 className="h-4 w-4" />, onSelect: () => setShowAnalytics(true), separated: true },
                { label: 'Delete', icon: <Trash2 className="h-4 w-4" />, danger: true, onSelect: () => setConfirmDelete(true), separated: true },
              ]}
              trigger={(props) => (
                <IconButton {...props} label="Conversation actions">
                  <MoreHorizontal className="h-5 w-5" />
                </IconButton>
              )}
            />
          )}
        </header>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto" aria-live="polite" aria-busy={busy || loadingConversation}>
        <div className="mx-auto w-full max-w-reading px-4 py-8 sm:px-6 lg:py-12">
          {loadingConversation ? (
            <div className="space-y-8" aria-label="Loading conversation">
              <Skeleton className="ml-auto h-12 w-2/3" />
              <div className="space-y-3"><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-11/12" /><Skeleton className="h-4 w-4/5" /></div>
              <Skeleton className="ml-auto h-12 w-1/2" />
            </div>
          ) : messages.length === 0 ? (
            <section className="pt-[6vh] lg:pt-[10vh]">
              <MonoLabel>{brand.appName}</MonoLabel>
              <div className="mt-4 flex items-center justify-between gap-6">
                <h1 className="font-display text-display-md text-ink text-balance">What would you like to know?</h1>
                <LiveOrb size={128} className="hidden sm:block" />
              </div>
              <p className="mt-4 max-w-xl text-body-lg text-ink-muted text-pretty">
                {isAdmin
                  ? "Answers come from your organization's documents, and every claim links to the passage it relies on."
                  : "Answers come from your organization's documents and are checked against them before you see them."}
              </p>
              {starters === null ? (
                <div className="mt-10 grid gap-3 sm:grid-cols-2" aria-label="Loading suggestions">
                  {[0, 1].map((i) => <Skeleton key={i} className="h-24 rounded-md" />)}
                </div>
              ) : starters === false ? (
                <div className="mt-10 rounded-lg bg-surface p-6 sm:p-8">
                  <MonoLabel>Getting started</MonoLabel>
                  <p className="mt-2 font-display text-heading-sm text-ink">No documents yet</p>
                  <p className="mt-1 max-w-md text-caption text-ink-muted">
                    {isAdmin ? 'Upload policies, handbooks or reports so answers have something to draw on.' : 'Ask an administrator to upload documents.'}
                  </p>
                  {isAdmin && (
                    <Button className="mt-5" leading={<Upload className="h-4 w-4" />} onClick={() => navigate('/documents')}>
                      Upload documents
                    </Button>
                  )}
                </div>
              ) : (
                (starters?.length ?? 0) > 0 && (
                  <div className="mt-10">
                    <MonoLabel as="h2" className="mb-3">Try asking</MonoLabel>
                    <ul className="grid gap-3 sm:grid-cols-2">
                      {(starters || []).map((question) => (
                        <li key={question}>
                          <button
                            type="button"
                            onClick={() => send(question)}
                            className="group flex h-full w-full items-end justify-between gap-4 rounded-md bg-surface p-4 text-left transition-colors hover:bg-surface-strong sm:p-5"
                          >
                            <span className="text-body text-ink text-pretty">{question}</span>
                            <ArrowRight className="mb-1 h-4 w-4 shrink-0 text-ink-muted transition-transform group-hover:translate-x-0.5 group-hover:text-ink" aria-hidden />
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                )
              )}
            </section>
          ) : (
            <div className="space-y-10">
              {meta.hasMoreBefore && (
                <div className="flex justify-center">
                  <Button variant="outline" size="sm" loading={loadingEarlier} onClick={loadEarlier}>
                    Load earlier messages
                  </Button>
                </div>
              )}
              {messages.map((message, index) => (
                <MessageBubble key={`${message.timestamp}-${index}`} message={message} />
              ))}
              {busy && <WorkingIndicator label="Searching your documents and writing an answer" startedAt={busySince ?? undefined} />}
              {failedQuery && !busy && (
                <Button variant="outline" size="sm" leading={<RotateCcw className="h-4 w-4" />} onClick={retry}>
                  Try again
                </Button>
              )}
              {lastIsAnswer && !busy && suggestions === null && (
                <div aria-label="Loading follow-up questions">
                  <MonoLabel as="h2" className="mb-3">Follow up</MonoLabel>
                  <div className="flex flex-col gap-3">
                    {[0, 1].map((i) => <Skeleton key={i} className={cn('h-5', i ? 'w-2/3' : 'w-4/5')} />)}
                  </div>
                </div>
              )}
              {lastIsAnswer && !busy && suggestions && suggestions.length > 0 && (
                <div className="animate-rise-in">
                  <MonoLabel as="h2" className="mb-3">Follow up</MonoLabel>
                  <ul className="flex flex-col gap-2">
                    {suggestions.slice(0, 2).map((suggestion) => (
                      <li key={suggestion}>
                        <button
                          type="button"
                          onClick={() => send(suggestion)}
                          className="group flex w-full items-center justify-between gap-3 border-b border-border py-2.5 text-left text-caption text-ink transition-colors hover:border-ink"
                        >
                          {suggestion}
                          <ArrowRight className="h-4 w-4 shrink-0 text-ink-muted group-hover:text-ink" aria-hidden />
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
          <div ref={bottom} />
        </div>
      </div>

      <div className="shrink-0 bg-canvas pb-[env(safe-area-inset-bottom)]">
        <div className="mx-auto w-full max-w-reading px-4 pb-3 pt-2 sm:px-6 sm:pb-5">
          <PromptBar ref={prompt} value={input} onChange={setInput} onSubmit={() => send()} busy={busy} />
          <p className="mt-2 text-center text-micro text-ink-muted">
            {isAdmin
              ? 'Answers can be wrong. Check the cited sources before important decisions.'
              : 'Answers can be wrong. Confirm important details with your team before acting on them.'}
          </p>
        </div>
      </div>

      <Modal
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title="Delete this conversation?"
        description="It moves to Recently deleted, where you can restore it."
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmDelete(false)}>Cancel</Button>
            <Button variant="danger" onClick={deleteConversation}>Delete</Button>
          </>
        }
      />
      {conversationId && showAnalytics && (
        <AnalyticsModal conversationId={conversationId} onClose={() => setShowAnalytics(false)} />
      )}
      {conversationId && showSelectiveExport && (
        <SelectiveExportModal onClose={() => setShowSelectiveExport(false)} conversationId={conversationId} />
      )}
    </div>
  );
}
