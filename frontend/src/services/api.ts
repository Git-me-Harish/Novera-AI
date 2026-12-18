import axios, { AxiosError, AxiosInstance, InternalAxiosRequestConfig } from 'axios';
import { apiBase } from '../utils/apiBase';

const API_VERSION = '/api/v1';

/*
 * The session. The access token lives only in this tab's memory: page scripts
 * never store it, so nothing persists it for another script to read. The
 * refresh token is an HttpOnly cookie this code cannot see; each page load
 * exchanges it for an access token (see refreshAccessToken).
 */
let accessToken: string | null = null;

export function getAccessToken(): string | null {
  return accessToken;
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

/*
 * Whether this browser probably holds a session cookie (the cookie itself is
 * unreadable). Not a secret and not trusted by anything: it only spares a
 * signed-out page load a refresh request the server would refuse.
 */
const SESSION_HINT_KEY = 'novera:session';

export function markSignedIn(): void {
  localStorage.setItem(SESSION_HINT_KEY, '1');
}

export function mayHaveSession(): boolean {
  return localStorage.getItem(SESSION_HINT_KEY) === '1';
}

// Versions before 6e.2 kept both tokens in localStorage: remove them.
try {
  localStorage.removeItem('access_token');
  localStorage.removeItem('refresh_token');
} catch {
  // Storage unavailable (private mode): nothing was stored either.
}

/** Fired when the session cannot be refreshed; AuthContext listens and signs out. */
export const AUTH_EXPIRED_EVENT = 'novera:auth-expired';
/** Fired when a support session can no longer act (revoked, expired, suspended). */
export const SUPPORT_ENDED_EVENT = 'novera:support-ended';
/**
 * Fired when the organization this tab acts in can no longer be used
 * (membership deactivated or ended, organization suspended). The detail is
 * the server's message; AuthContext reloads the account to show why.
 */
export const ORGANIZATION_UNAVAILABLE_EVENT = 'novera:organization-unavailable';
/** Fired when a refresh moved the session to another organization (the old one is no longer usable). */
export const ORGANIZATION_CHANGED_EVENT = 'novera:organization-changed';
/** Server codes for a request the acting organization can no longer make. */
export const ORGANIZATION_PROBLEMS = ['membership_ended', 'organization_suspended'] as const;

/*
 * The organization the session acts in. Shared by every tab (like the
 * tokens), so a switch in one tab is seen by the others, which reload.
 */
export const ACTING_ORGANIZATION_KEY = 'novera:organization';

export function getActingOrganization(): string | null {
  return localStorage.getItem(ACTING_ORGANIZATION_KEY);
}

export function setActingOrganization(organizationId: string | null | undefined): void {
  if (organizationId) localStorage.setItem(ACTING_ORGANIZATION_KEY, organizationId);
  else localStorage.removeItem(ACTING_ORGANIZATION_KEY);
}

/* ── Chat history ─────────────────────────────────────────────────────────── */

/** Search snippets wrap matches in these control characters (never in user text). */
export const HIGHLIGHT_START = '\u0002';
export const HIGHLIGHT_END = '\u0003';

export interface ConversationSummary {
  id: string;
  title: string;
  title_source: 'default' | 'auto' | 'user';
  is_pinned: boolean;
  is_archived: boolean;
  message_count: number;
  last_message_at: string;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  /** Latest message, trimmed. */
  preview: string | null;
  /** Best search match with highlight markers; only present when searching. */
  snippet: string | null;
}

export interface ConversationPage {
  items: ConversationSummary[];
  next_cursor: string | null;
  retention_days: number;
}

export interface StoredMessage {
  id: string;
  sequence: number;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: string;
  metadata: ChatMessage['metadata'] & Record<string, unknown>;
}

export interface ConversationDetail extends ConversationSummary {
  user_id: string;
  metadata: Record<string, unknown>;
  context: Record<string, unknown>;
  messages: StoredMessage[];
  has_more_before: boolean;
}

export interface ConversationStats {
  total: number;
  pinned: number;
  archived: number;
  deleted: number;
  messages: number;
}

export type ConversationListView = 'all' | 'pinned' | 'archived' | 'deleted';

/** @deprecated kept for older components; use ConversationDetail. */
export type Conversation = ConversationDetail;


/* ── Organization membership & administration ─────────────────────────── */

export type RegistrationMode = 'invite_only' | 'self_serve' | 'disabled';
export type InvitableRole = 'user' | 'admin' | 'org_admin';

export interface Invitation {
  id: string;
  email: string;
  role: InvitableRole;
  status: 'pending' | 'accepted' | 'revoked' | 'expired';
  created_at: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  invited_by: string | null;
  access_until?: string | null;
}

export interface CreatedInvitation extends Invitation {
  email_sent: boolean;
  /** Shown once; only a hash is stored server-side. */
  invite_url: string;
}

export interface InvitationPreview {
  email: string;
  role: InvitableRole;
  organization: string;
  expires_at: string;
  /** When their access to the organization ends, if it does. */
  access_until: string | null;
  /** The address already has an account: accept by signing in, not by creating one. */
  existing_account: boolean;
}

export interface OrganizationSummary {
  id: string;
  name: string;
  display_name: string | null;
  role?: string;
}

export interface QuotaEntry {
  limit: number | null;
  used: number | null;
  remaining: number | null;
  percent: number | null;
}

export interface OrganizationUsage {
  organization_id: string;
  status: 'active' | 'suspended';
  quotas: {
    users: QuotaEntry;
    documents: QuotaEntry;
    storage_bytes: QuotaEntry;
    pending_invitations: number;
  };
  rate_limits: {
    chat_per_minute: number;
    upload_per_minute: number;
    api_per_minute: number;
    chat_messages_per_day: number;
    chat_concurrent: number;
  };
  consumption: Consumption;
}

/** Model features metered per organization (app/services/tenancy/metering.py). */
export type UsageFeature =
  | 'answers' | 'assistant' | 'answer_keys' | 'document_embeddings'
  | 'query_embeddings' | 'reranking' | 'voice';

export interface FeatureUsage {
  feature: UsageFeature;
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  /** Calls made with the organization's own provider keys. */
  own_key_calls: number;
  /** Estimated USD; null when this reader may not see any cost for the feature. */
  cost_usd: number | null;
}

/** Usage over the last `days` days, today included. */
export interface Consumption {
  days: number;
  since: string;
  features: FeatureUsage[];
  requests: Record<'chat_requests' | 'upload_requests' | 'api_requests' | 'voice_requests' | 'export_requests', number>;
  daily: { day: string; tokens: number; requests: number }[];
  tokens: number;
  cost_usd: number;
  /** Calls whose model has no price set; their cost is not in cost_usd. */
  unpriced_calls: number;
  /** "own_keys": cost covers only calls made with the organization's own keys. */
  cost_scope: 'all' | 'own_keys';
}

export interface AuditEvent {
  id: string;
  created_at: string;
  organization_id: string | null;
  /** Platform events only: the organization the event concerns. */
  subject_organization_id?: string | null;
  actor_user_id: string | null;
  actor_email: string | null;
  actor_role: string | null;
  action: string;
  outcome: 'success' | 'failure' | 'denied';
  target_type: string | null;
  target_id: string | null;
  ip_address: string | null;
  user_agent: string | null;
  request_id: string | null;
  details: Record<string, unknown>;
}

/* ── Branding ────────────────────────────────────────────────────────────── */

export type BrandAssetKind = 'light' | 'dark' | 'favicon' | 'sign_in';

/** The parts of the organization customization record the app uses. */
export interface OrganizationBranding {
  branding: {
    app_name: string | null;
    app_tagline: string | null;
    logo_url: string | null;
    logo_dark_url: string | null;
    favicon_url: string | null;
  };
  advanced?: {
    custom_settings?: Record<string, unknown> & {
      /** Organization theme, version 2 (see src/theme/tokens.ts ThemeDoc). */
      theme?: unknown;
      /** Phase 4 colour slots, read only for migration. */
      brand?: { mark_color?: string | null; action_color?: string | null };
    };
  };
}

/* ── AI model settings (per organization) ───────────────────────────────── */

export interface AIProvider {
  id: string;
  label: string;
  capabilities: ('chat' | 'embedding' | 'rerank')[];
  default_base_url: string | null;
  requires_api_key: boolean;
  requires_base_url: boolean;
  note: string;
}

export interface AISettings {
  organization_id: string;
  chat: null | {
    provider: string;
    model: string;
    base_url: string | null;
    api_key_set: boolean;
    api_key_hint: string | null;
    uses_platform_credentials: boolean;
  };
  temperature: number | null;
  max_response_tokens: number | null;
  allow_platform_fallback: boolean;
  /** The order models are tried in, e.g. ["anthropic:claude-x", "openai:gpt"]. */
  effective_chat_models: string[];
  platform_defaults: {
    chat: string | null;
    temperature: number;
    max_response_tokens: number;
    embedding: string | null;
    embedding_dimensions: number;
    rerank: string;
  };
}

export interface AISettingsInput {
  /** null = use the platform default model. */
  chat: null | {
    provider: string;
    model: string;
    base_url?: string | null;
    /** undefined keeps the stored key, "" removes it, anything else replaces it. */
    api_key?: string;
  };
  temperature: number | null;
  max_response_tokens: number | null;
  allow_platform_fallback: boolean;
}

export interface ModelProbe {
  provider: string;
  model?: string;
  base_url?: string | null;
  api_key?: string;
}

export type ProbeFailure = 'billing_or_credits' | 'rate_limited_or_unavailable' | 'unauthorized' | 'model_not_found' | 'rejected' | 'blocked_or_empty';

export interface ModelTestResult {
  ok: boolean;
  reason: ProbeFailure | null;
  status?: number;
  latency_ms?: number;
  model?: string;
}

/* ── Domain types ───────────────────────────────────────────────────────── */

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  timestamp?: string;
  metadata?: {
    sources?: Source[];
    confidence?: string;
    citations?: any[];
    error?: boolean;
    reformulated_query?: string;
    grounding?: Grounding | null;
    /** Why generation ended; "provider_unavailable" marks an outage notice. */
    finish_reason?: string | null;
    /** Follow-up questions already written for this answer. */
    follow_ups?: string[];
    /**
     * The answer drew on a knowledge base this person can no longer read;
     * the server replaced its text with a notice.
     */
    withheld?: boolean;
  };
}

/** How the answer was checked against its sources before it was shown. */
export interface Grounding {
  verdict: 'grounded' | 'repaired' | 'abstained' | 'ungrounded' | 'not_applicable';
  facts?: number;
  supported?: number;
  doubtful?: number;
  /** Statements removed because the sources did not support them. */
  removed?: number;
  /** The answer covers only part of the question. */
  partial?: boolean;
  sources_checked?: number;
  verifier?: 'model' | 'unavailable' | null;
}

export interface ChatRequest {
  query: string;
  conversation_id?: string | null;
  doc_type?: string;
  department?: string;
  stream?: boolean;
}

export interface Source {
  document: string;
  document_id?: string | null;
  page: number | null;
  section: string | null;
  chunk_id: string;
  /** The cited passage (first ~600 characters of the chunk). */
  excerpt?: string | null;
}

export interface ChatResponse {
  answer: string;
  conversation_id: string;
  sources: Source[];
  citations: any[];
  confidence: string;
  status: string;
  suggestions?: string[];
  grounding?: Grounding | null;
  metadata: {
    chunks_used?: number;
    finish_reason?: string | null;
    tokens?: any;
    searched_documents?: boolean;
    retrieval_metadata?: any;
    context_summary?: {
      primary_document?: string;
      active_documents?: string[];
      recent_time_period?: string;
      message_count?: number;
      last_intent?: string;
    };
    query_reformulated?: boolean;
  };
}

export interface Document {
  id: string;
  /** The knowledge base it belongs to: who can read it follows the base. */
  knowledge_base_id: string;
  filename: string;
  doc_type: string;
  department: string | null;
  total_pages: number;
  total_chunks: number;
  status: string;
  upload_date: string;
  processed_date: string | null;
}


export interface AdminUser {
  id: string;
  email: string;
  username: string;
  full_name: string | null;
  role: string;
  is_active: boolean;
  is_verified: boolean;
  created_at: string;
  last_login: string | null;
  document_count: number;
  /** When their access to this organization ends, if it does. */
  access_until?: string | null;
}

export interface UserStats {
  total_users: number;
  active_users: number;
  admin_users: number;
  regular_users: number;
  verified_users: number;
}

export interface SystemStats {
  total_users: number;
  total_documents: number;
  total_chunks: number;
  active_sessions: number;
  storage_used_mb: number;
}

export interface TokenStats {
  conversation_id: string;
  summary: {
    total_messages: number;
    total_tokens: number;
    cached_tokens: number;
    prompt_tokens: number;
    completion_tokens: number;
    cache_efficiency_percent: number;
    total_cost_usd: number;
    avg_tokens_per_message: number;
    avg_cost_per_message: number;
  };
  messages: MessageTokenStat[];
  pricing_info: {
    model: string;
    cached_token_price: number;
    regular_token_price: number;
    currency: string;
  };
}

export interface MessageTokenStat {
  message_id: string;
  timestamp: string;
  tokens: {
    total: number;
    cached: number;
    prompt: number;
    completion: number;
  };
  cost_usd: number;
}

export interface ChunkData {
  id: string;
  document_id: string;
  chunk_index: number;
  content: string;
  chunk_type: string;
  page_numbers: number[];
  section_title: string | null;
  token_count: number;
  title: string | null;
  is_edited: boolean;
  edited_at: string | null;
  edited_by: string | null;
  edit_count: number;
  metadata: any;
}

export interface DocumentInfo {
  id: string;
  filename: string;
  original_filename: string;
  file_size_mb: number;
  doc_type: string;
  department: string | null;
  total_pages: number;
  total_chunks: number;
  has_tables: boolean;
  has_images: boolean;
  status: string;
  upload_date: string;
  processed_date: string | null;
  mime_type: string;
  preview_type: string;
  is_previewable: boolean;
}

export interface EditHistoryItem {
  id: string;
  edited_at: string;
  edited_by: string;
  /** Editor's name or email; null when the account no longer exists. */
  edited_by_name?: string | null;
  old_content: string;
  new_content: string;
  change_summary: string | null;
  metadata: any;
}

export interface DocumentEditStats {
  total_chunks: number;
  edited_chunks: number;
  unedited_chunks: number;
  total_edits: number;
  edit_percentage: number;
}

/* ── Transport ────────────────────────────────────────────────────────────── */

export const apiClient: AxiosInstance = axios.create({
  baseURL: `${apiBase}${API_VERSION}`,
  headers: { 'Content-Type': 'application/json' },
  // Answers can take a while; uploads set their own timeout.
  timeout: 60_000,
  // Sign-in and sign-out set and delete the refresh cookie, also when the
  // API is on another origin of the same site.
  withCredentials: true,
});
const client = apiClient;

/* ── Support sessions ─────────────────────────────────────────────────────────
 * A member of Novera's staff working inside an organization under a support
 * grant. The support token is kept per browser tab (sessionStorage), apart
 * from the staff sign-in: the organization's requests carry it, the console's
 * and sign-in requests keep the staff token. The server re-checks the grant
 * on every request.
 */
const SUPPORT_SESSION_KEY = 'novera:support-session';

export interface SupportSession {
  token: string;
  expires_at: string;
  grant_id: string;
  organization_name: string | null;
}

export function getSupportSession(): SupportSession | null {
  try {
    const raw = sessionStorage.getItem(SUPPORT_SESSION_KEY);
    return raw ? (JSON.parse(raw) as SupportSession) : null;
  } catch {
    return null;
  }
}

export function setSupportSession(session: SupportSession): void {
  sessionStorage.setItem(SUPPORT_SESSION_KEY, JSON.stringify(session));
}

export function clearSupportSession(): void {
  sessionStorage.removeItem(SUPPORT_SESSION_KEY);
}

/** Requests a support session makes as itself: the organization's routes and "who am I". */
const actsAsSupport = (url: string | undefined) =>
  !url?.startsWith('/platform') && (!url?.startsWith('/auth/') || url === '/auth/me');

type TrackedRequest = InternalAxiosRequestConfig & { _retried?: boolean; _support?: boolean };

client.interceptors.request.use((config: TrackedRequest) => {
  const support = getSupportSession();
  config._support = Boolean(support) && actsAsSupport(config.url);
  const token = config._support ? support!.token : accessToken;
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

let supportRenewal: Promise<string | null> | null = null;

/** A fresh support token for the same grant (single-flight); null once the grant has ended. */
function renewSupportSession(): Promise<string | null> {
  if (!supportRenewal) {
    supportRenewal = (async () => {
      const current = getSupportSession();
      if (!current) return null;
      try {
        const res = await client.post<{ access_token: string; expires_at: string }>(
          `/platform/support-grants/${current.grant_id}/session`,
        );
        setSupportSession({ ...current, token: res.data.access_token, expires_at: res.data.expires_at });
        return res.data.access_token;
      } catch {
        return null;
      } finally {
        supportRenewal = null;
      }
    })();
  }
  return supportRenewal;
}

/** Leave the support session; the app returns to the staff member's own account. */
export function endSupportSession(message?: string): void {
  clearSupportSession();
  window.dispatchEvent(new CustomEvent(SUPPORT_ENDED_EVENT, { detail: message }));
}

let refreshInFlight: Promise<string | null> | null = null;

/** Tabs share the refresh cookie; this lock makes them refresh one at a time. */
const REFRESH_LOCK = 'novera-refresh';

function oneTabAtATime<T>(task: () => Promise<T>): Promise<T> {
  const locks = typeof navigator !== 'undefined' ? navigator.locks : undefined;
  // request() resolves to what the task resolves to (its typing nests the promise).
  return locks?.request ? (locks.request(REFRESH_LOCK, task) as unknown as Promise<T>) : task();
}

/**
 * Exchange the refresh cookie for a new access token (the server replaces the
 * cookie too). Single-flight within the tab, and one tab at a time: a tab
 * that waited sends the cookie the previous tab received, never a replaced
 * one (which the server would take for a stolen copy and sign out).
 * Resolves to null when there is no session.
 */
export function refreshAccessToken(): Promise<string | null> {
  if (!mayHaveSession()) return Promise.resolve(null);
  if (!refreshInFlight) {
    refreshInFlight = oneTabAtATime(async () => {
      const acting = getActingOrganization();
      try {
        const res = await axios.post<{ access_token: string; organization_id?: string | null }>(
          `${apiBase}${API_VERSION}/auth/refresh`,
          { organization_id: acting },
          { timeout: 15_000, withCredentials: true }
        );
        accessToken = res.data.access_token;
        // The server keeps the organization while the person may still act
        // there; otherwise it moves them to where they land.
        const now = res.data.organization_id ?? null;
        if (acting && now !== acting) {
          setActingOrganization(now);
          window.dispatchEvent(new Event(ORGANIZATION_CHANGED_EVENT));
        }
        return res.data.access_token;
      } catch {
        return null;
      }
    }).finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

export function clearSession(): void {
  // Only our own keys: other preferences in localStorage must survive sign-out.
  accessToken = null;
  localStorage.removeItem(SESSION_HINT_KEY);
  localStorage.removeItem(ACTING_ORGANIZATION_KEY);
  clearSupportSession();
}

const NO_REFRESH_PATHS = ['/auth/login', '/auth/refresh', '/auth/register', '/auth/logout'];

client.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as TrackedRequest | undefined;
    if (original?._support) {
      const data = error.response?.data as { code?: string; detail?: string } | undefined;
      if (error.response?.status === 401 && !original._retried) {
        // The support token ran out: renew it while the grant lasts.
        original._retried = true;
        const token = await renewSupportSession();
        if (token) return client(original);
        endSupportSession('Support access has ended.');
      } else if (error.response?.status === 403 && data?.code === 'support_session_ended') {
        endSupportSession(data.detail);
      }
      return Promise.reject(error);
    }
    const isAuthCall = NO_REFRESH_PATHS.some((p) => original?.url?.startsWith(p));
    if (error.response?.status === 401 && original && !original._retried && !isAuthCall) {
      original._retried = true;
      const token = await refreshAccessToken();
      if (token) {
        original.headers.Authorization = `Bearer ${token}`;
        return client(original);
      }
      clearSession();
      window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
    }
    const refusal = error.response?.data as { code?: string; detail?: string } | undefined;
    if (error.response?.status === 403 && ORGANIZATION_PROBLEMS.includes(refusal?.code as never)) {
      window.dispatchEvent(new CustomEvent(ORGANIZATION_UNAVAILABLE_EVENT, { detail: refusal?.detail }));
    }
    return Promise.reject(error);
  }
);

/** The server's error message for display, without leaking request data. */
export function errorMessage(error: unknown, fallback = 'Something went wrong'): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as { detail?: unknown; message?: string } | undefined;
    if (typeof data?.detail === 'string') return data.detail;
    if (Array.isArray(data?.detail)) return 'Please check the highlighted fields';
    if (data?.message) return data.message;
    if (error.code === 'ECONNABORTED') return 'The request timed out. Please try again.';
    if (!error.response) return 'Cannot reach the server. Check your connection.';
  }
  return fallback;
}

/**
 * Turn a FastAPI 422 into a readable Error. Never logs: validation errors echo
 * the submitted input, which for login is the password.
 */
function throwValidationError(error: unknown): void {
  const detail = axios.isAxiosError(error)
    ? (error.response?.data as { detail?: unknown } | undefined)?.detail
    : undefined;
  if (Array.isArray(detail)) {
    throw new Error(
      detail
        .map((item: { loc?: unknown[]; msg?: string }) =>
          `${(item.loc ?? []).filter((part) => part !== 'body').join('.')}: ${item.msg ?? 'invalid'}`)
        .join('; ')
    );
  }
}

function downloadFilename(header: string | undefined, fallback: string): string {
  const match = header?.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
  return match ? decodeURIComponent(match[1]) : fallback;
}

/** Save a Blob as a file in the browser. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

/* ── Golden evaluation sets ────────────────────────────────────────────── */

export type EvalCategory =
  | 'fact' | 'list' | 'multi_passage' | 'cross_document' | 'conversation' | 'unanswerable' | 'messy';
export type EvalCaseStatus = 'draft' | 'approved' | 'rejected';

export interface EvalGeneration {
  state: 'idle' | 'running' | 'cancelling' | 'cancelled' | 'done' | 'failed' | 'interrupted';
  progress?: { wanted: number; written: number; discarded: number; calls: number; failed_calls: number };
  error?: string;
  started_at?: string;
  finished_at?: string;
}

export interface EvalSetSummary {
  id: string;
  name: string;
  version: number;
  status: 'draft' | 'frozen';
  target_size: number;
  totals: Record<EvalCaseStatus, number>;
  categories: ({ category: EvalCategory; target: number } & Record<EvalCaseStatus, number>)[];
  generation: EvalGeneration;
  created_at: string | null;
  frozen_at: string | null;
}

export interface EvalSetDetail extends EvalSetSummary {
  documents: { document_id: string; document: string; approved: number; draft: number; minimum: number }[];
}

export interface EvalCaseSummary {
  id: string;
  key: string;
  category: EvalCategory;
  variant: string;
  answer_type: string;
  question: string;
  status: EvalCaseStatus;
  origin: 'generated' | 'imported' | 'manual';
  should_abstain: boolean;
  warnings: number;
  reviewed_at: string | null;
}

export interface EvalEvidence {
  chunk_id: string | null;
  document_id: string | null;
  document: string | null;
  quote: string;
  pages: number[] | null;
}

export interface EvalPassage {
  chunk_id: string;
  document_id: string;
  document: string;
  pages: number[];
  content: string;
  highlights: { evidence: number; start: number; end: number }[];
}

export interface EvalCaseDetail extends EvalCaseSummary {
  turns: { role: 'user' | 'assistant'; content: string }[];
  expected_answer: string;
  acceptable_answers: string[];
  evidence: EvalEvidence[];
  must_cite: boolean;
  checks: { name: string; ok: boolean | null; message: string }[];
  review_notes: string;
  passages: EvalPassage[];
}

export interface EvalCaseUpdate {
  question?: string;
  turns?: { role: 'user' | 'assistant'; content: string }[];
  expected_answer?: string;
  acceptable_answers?: string[];
  evidence?: { chunk_id: string; quote: string }[];
  should_abstain?: boolean;
  answer_type?: string;
  status?: EvalCaseStatus;
  review_notes?: string;
}

/* ── API ──────────────────────────────────────────────────────────────── */

class APIService {
  async healthCheck() {
    try {
      const response = await client.get('/health');
      return response.data;
    } catch (error) {
      throw error;
    }
  }

  async sendChatMessage(request: ChatRequest): Promise<ChatResponse> {
    const response = await client.post('/chat', request);
    return response.data;
  }

  /** Starter questions written from the organization's own documents. */
  /** Up to two follow-up questions for the latest answer in a conversation. */
  async getFollowUps(conversationId: string): Promise<string[]> {
    const response = await client.get<{ questions?: string[] }>(`/chat/conversations/${conversationId}/follow-ups`);
    return response.data.questions ?? [];
  }

  /** Transcribes a recorded question (voice input when the browser cannot). */
  async transcribeSpeech(audio: Blob, language?: string): Promise<string> {
    const form = new FormData();
    form.append('audio', audio, 'question.wav');
    if (language) form.append('language', language.slice(0, 16));
    const response = await client.post<{ text: string }>('/chat/transcribe', form, {
      timeout: 45_000,
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data.text ?? '';
  }

  /** Starter questions, and whether the organization has any searchable document. */
  async getStarterQuestions(): Promise<{ questions: string[]; has_documents: boolean }> {
    const response = await client.get<{ questions?: string[]; has_documents?: boolean }>('/chat/starters');
    return { questions: response.data.questions ?? [], has_documents: Boolean(response.data.has_documents) };
  }

  async getConversationAnalytics(conversationId: string): Promise<any> {
    const response = await client.get(`/chat/conversations/${conversationId}/analytics`);
    return response.data;
  }

  async getConversationTokenStats(conversationId: string): Promise<TokenStats> {
    const response = await client.get(`/chat/conversations/${conversationId}/token-stats`);
    return response.data;
  }

  async uploadDocument(
    file: File,
    docType: string,
    department?: string,
    onProgress?: (fraction: number) => void,
    knowledgeBaseId?: string
  ): Promise<any> {
    const formData = new FormData();
    formData.append('file', file);

    const params: any = { doc_type: docType };
    if (department) params.department = department;
    // Without one, the server puts the document in the General base.
    if (knowledgeBaseId) params.knowledge_base_id = knowledgeBaseId;

    const response = await client.post('/documents/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
      params,
      onUploadProgress: (e) => e.total && onProgress?.(e.loaded / e.total),
    });
    return response.data;
  }

  async uploadDocuments(
    files: File[],
    docType: string,
    department?: string,
    onProgress?: (fraction: number) => void,
    knowledgeBaseId?: string
  ): Promise<any> {
    const formData = new FormData();
    files.forEach((file) => formData.append('files', file));

    const params: any = { doc_type: docType };
    if (department) params.department = department;
    if (knowledgeBaseId) params.knowledge_base_id = knowledgeBaseId;

    const response = await client.post('/documents/upload-multiple', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      params,
      onUploadProgress: (e) => e.total && onProgress?.(e.loaded / e.total),
    });
    return response.data;
  }

  async getDocuments(params?: {
    skip?: number;
    limit?: number;
    doc_type?: string;
    status?: string;
    department?: string;
  }): Promise<{ total: number; documents: Document[] }> {
    const response = await client.get('/documents', { params });
    return response.data;
  }

  /**
   * Every document the user can see, fetched in pages of 100 (the API's
   * maximum page size) and capped so a very large library cannot stall the page.
   */
  async listEveryDocument(maxDocuments = 5000): Promise<Document[]> {
    const pageSize = 100;
    const all: Document[] = [];
    for (let skip = 0; skip < maxDocuments; skip += pageSize) {
      const { total, documents } = await this.getDocuments({ skip, limit: pageSize });
      all.push(...documents);
      if (documents.length < pageSize || all.length >= total) break;
    }
    return all;
  }

  async getDocumentStatus(documentId: string): Promise<any> {
    const response = await client.get(`/documents/${documentId}/status`);
    return response.data;
  }

  async deleteDocument(documentId: string): Promise<void> {
    await client.delete(`/documents/${documentId}`);
  }

  async search(query: string, topK: number = 5, docType?: string) {
    const response = await client.post('/search', null, {
      params: { query, top_k: topK, doc_type: docType },
    });
    return response.data;
  }

  async register(
    email: string,
    username: string,
    password: string,
    fullName?: string,
    organizationName?: string
  ): Promise<any> {
    try {
      const response = await client.post('/auth/register', {
        email,
        username,
        password,
        full_name: fullName,
        organization_name: organizationName,
      });
      
      return response.data;
      
    } catch (error: any) {
      if (error.response?.status === 422) {
        throwValidationError(error);
      }
      throw error;
    }
  }

  async login(email: string, password: string): Promise<any> {
    try {
      
      const response = await client.post('/auth/login', {
        email: email,
        password: password,
      });
      
      
      return response.data;
      
    } catch (error: any) {
      
      if (error.response?.status === 422) {
        throwValidationError(error);
      }
      
      throw error;
    }
  }

  /** Sign out this browser: the server ends the session in the refresh cookie and deletes it. */
  async logout(): Promise<void> {
    await client.post('/auth/logout');
  }

  async getCurrentUser(): Promise<any> {
    const response = await client.get('/auth/me');
    return response.data;
  }

  /** A new access token acting in another of the person's organizations. */
  async switchOrganization(organizationId: string): Promise<{ access_token: string; user: any }> {
    const response = await client.post('/auth/switch-organization', { organization_id: organizationId });
    return response.data;
  }

  async updateProfile(data: {
    full_name?: string;
    avatar_url?: string;
    preferences?: Record<string, any>;
    metadata?: Record<string, any>;
  }): Promise<any> {
    const response = await client.put('/auth/profile', data);
    return response.data;
  }

  async changePassword(
    currentPassword: string,
    newPassword: string
  ): Promise<void> {
    await client.post('/auth/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
    });
  }

  async forgotPassword(email: string): Promise<any> {
  try {
    const response = await client.post('/auth/forgot-password', {
      email,
    });
    return response.data;
  } catch (error: any) {
    throw error;
  }
}

  async verifyResetToken(token: string): Promise<any> {
    try {
      const response = await client.post('/auth/verify-reset-token', {
        token,
      });
      return response.data;
    } catch (error: any) {
      throw error;
    }
  }

  async resetPassword(token: string, newPassword: string): Promise<any> {
    try {
      const response = await client.post('/auth/reset-password', {
        token,
        new_password: newPassword,
      });
      return response.data;
    } catch (error: any) {
      throw error;
    }
  }

  async verifyEmail(token: string): Promise<any> {
    try {
      const response = await client.post('/auth/verify-email', {
        token,
      });
      return response.data;
    } catch (error: any) {
      throw error;
    }
  }

  async resendVerificationEmail(): Promise<any> {
    try {
      const response = await client.post('/auth/resend-verification');
      return response.data;
    } catch (error: any) {
      throw error;
    }
  }

  async getUsers(params?: {
    skip?: number;
    limit?: number;
    role?: string;
    is_active?: boolean;
    search?: string;
  }): Promise<{ total: number; users: AdminUser[] }> {
    const response = await client.get('/admin/users', { params });
    return response.data;
  }

  async getUserStats(): Promise<UserStats> {
    const response = await client.get('/admin/users/stats');
    return response.data;
  }

  async getSystemStats(): Promise<SystemStats> {
    const response = await client.get('/admin/stats/system');
    return response.data;
  }

  async createUser(data: {
    email: string;
    username: string;
    password: string;
    full_name?: string;
    role: string;
    is_active: boolean;
    access_until?: string | null;
  }): Promise<any> {
    const response = await client.post('/admin/users', data);
    return response.data;
  }

  async getUserDetails(userId: string): Promise<any> {
    const response = await client.get(`/admin/users/${userId}`);
    return response.data;
  }

  async updateUser(
    userId: string,
    data: {
      full_name?: string;
      role?: string;
      is_active?: boolean;
      is_verified?: boolean;
      access_until?: string | null;
    }
  ): Promise<any> {
    const response = await client.put(`/admin/users/${userId}`, data);
    return response.data;
  }

  /** Remove someone from the organization; their account goes too only if it was their only one. */
  async deleteUser(userId: string): Promise<{ account_deleted: boolean }> {
    const response = await client.delete<{ account_deleted: boolean }>(`/admin/users/${userId}`);
    return response.data;
  }

  async resetUserPassword(userId: string, newPassword: string): Promise<void> {
    // In the body: query strings are written to access logs.
    await client.post(`/admin/users/${userId}/reset-password`, { new_password: newPassword });
  }

  async getAllDocuments(params?: {
    skip?: number;
    limit?: number;
    doc_type?: string;
    status?: string;
    user_id?: string;
  }): Promise<{ total: number; documents: any[] }> {
    const response = await client.get('/admin/documents', { params });
    return response.data;
  }

  async getDocumentInfo(documentId: string): Promise<DocumentInfo> {
    const response = await client.get(`/documents/${documentId}/info`);
    return response.data;
  }

  /** Rename a document or change its type/department (admin). */
  async updateDocument(
    documentId: string,
    changes: { filename?: string; doc_type?: string; department?: string | null }
  ): Promise<DocumentInfo> {
    const response = await client.patch(`/documents/${documentId}`, changes);
    return response.data;
  }

  async getDocumentChunks(documentId: string): Promise<ChunkData[]> {
    const response = await client.get(`/documents/${documentId}/chunks`);
    return response.data;
  }

  async getTextPreview(documentId: string, maxChars: number = 5000): Promise<any> {
    const response = await client.get(`/documents/${documentId}/preview/text`, {
      params: { max_chars: maxChars }
    });
    return response.data;
  }

  async downloadDocument(documentId: string): Promise<Blob> {
    const response = await client.get(`/documents/${documentId}/download`, {
      responseType: 'blob'
    });
    return response.data;
  }

  async editChunk(chunkId: string, newContent: string, metadata?: any): Promise<ChunkData> {
    const response = await client.put(`/chunks/${chunkId}/edit`, {
      chunk_id: chunkId,
      new_content: newContent,
      metadata: metadata
    });
    return response.data;
  }

  async batchEditChunks(edits: Array<{ chunk_id: string; new_content: string }>): Promise<any> {
    const response = await client.post('/chunks/batch-edit', { edits });
    return response.data;
  }

  async revertChunk(chunkId: string): Promise<void> {
    await client.post(`/chunks/${chunkId}/revert`);
  }

  async deleteChunk(chunkId: string): Promise<void> {
    await client.delete(`/chunks/${chunkId}`);
  }

  async getChunkHistory(chunkId: string, limit: number = 10): Promise<EditHistoryItem[]> {
    const response = await client.get(`/chunks/${chunkId}/history`, {
      params: { limit }
    });
    return response.data;
  }

  async getDocumentEditStats(documentId: string): Promise<DocumentEditStats> {
    const response = await client.get(`/documents/${documentId}/edit-stats`);
    return response.data;
  }

  // ── Branding (curated slots; see BrandContext) ──────────────────────────

  /** Branding for the signed-in user's organization (public default when signed out). */
  async getCurrentCustomization(): Promise<OrganizationBranding> {
    const response = await client.get<OrganizationBranding>('/customization/current');
    return response.data;
  }

  async getBranding(): Promise<OrganizationBranding> {
    const response = await client.get<OrganizationBranding>('/admin/customization');
    return response.data;
  }

  /** Text and colour slots. `custom_settings` is replaced whole: pass the merged object. */
  async updateBranding(data: {
    app_name?: string;
    app_tagline?: string;
    custom_settings?: Record<string, unknown>;
  }): Promise<OrganizationBranding> {
    const response = await client.put<OrganizationBranding>('/admin/customization', data);
    return response.data;
  }

  async uploadBrandAsset(file: File, kind: BrandAssetKind): Promise<OrganizationBranding> {
    const formData = new FormData();
    formData.append('file', file);
    const response = await client.post<{ customization: OrganizationBranding }>('/admin/customization/logo', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      params: { logo_type: kind },
    });
    return response.data.customization;
  }

  /** Store a sign-in page image; returns its URL for the theme to reference. */
  async uploadSignInImage(file: File): Promise<string> {
    const formData = new FormData();
    formData.append('file', file);
    const response = await client.post<{ url: string }>('/admin/customization/logo', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      params: { logo_type: 'sign_in' },
    });
    return response.data.url;
  }

  async deleteBrandAsset(kind: BrandAssetKind): Promise<void> {
    await client.delete('/admin/customization/logo', { params: { logo_type: kind } });
  }

  // ── Chunk titles ──────────────────────────────────────────────────────────

  async generateChunkTitle(chunkId: string): Promise<any> {
    const response = await client.post(`/chunks/${chunkId}/generate-title`);
    return response.data;
  }

  async generateAllTitles(documentId: string): Promise<any> {
    // One model call per chunk, synchronously: allow well past the default timeout.
    const response = await client.post(`/documents/${documentId}/generate-all-titles`, null, { timeout: 600_000 });
    return response.data;
  }

  async updateChunkTitle(chunkId: string, title: string): Promise<any> {
    const response = await client.put(`/chunks/${chunkId}/title`, null, {
      params: { title }
    });
    return response.data;
  }

  // ── Organization membership & administration ──────────────────────────────

  async getRegistrationMode(): Promise<RegistrationMode> {
    const response = await client.get<{ mode: RegistrationMode }>('/auth/registration-mode');
    return response.data.mode;
  }

  async previewInvitation(token: string): Promise<InvitationPreview> {
    const response = await client.get<InvitationPreview>(`/auth/invitations/${encodeURIComponent(token)}`);
    return response.data;
  }

  async acceptInvitation(data: { token: string; username: string; password: string; full_name?: string }) {
    const response = await client.post('/auth/invitations/accept', data);
    return response.data;
  }

  /** Someone already signed in accepts an invitation sent to their address; returns a token acting there. */
  async acceptInvitationSignedIn(token: string): Promise<{ access_token: string; user: any }> {
    const response = await client.post('/auth/invitations/accept-signed-in', { token });
    return response.data;
  }

  async listInvitations(status?: Invitation['status']): Promise<Invitation[]> {
    const response = await client.get<{ items: Invitation[] }>('/organization/invitations', {
      params: { status },
    });
    return response.data.items;
  }

  async createInvitation(
    email: string,
    role: InvitableRole = 'user',
    accessUntil?: string | null,
  ): Promise<CreatedInvitation> {
    const response = await client.post<CreatedInvitation>('/organization/invitations', {
      email, role, access_until: accessUntil || null,
    });
    return response.data;
  }

  async revokeInvitation(invitationId: string): Promise<Invitation> {
    const response = await client.delete<Invitation>(`/organization/invitations/${invitationId}`);
    return response.data;
  }

  async resendInvitation(invitationId: string): Promise<CreatedInvitation> {
    const response = await client.post<CreatedInvitation>(`/organization/invitations/${invitationId}/resend`);
    return response.data;
  }

  async getOrganizationUsage(days = 30): Promise<OrganizationUsage> {
    const response = await client.get<OrganizationUsage>('/organization/usage', { params: { days } });
    return response.data;
  }

  /**
   * Download everything the organization has stored, as one ZIP file. Owner
   * only; one at a time and a few a day (the server says which, if refused).
   */
  async downloadOrganizationExport(): Promise<string> {
    try {
      const response = await client.post('/organization/export', null, { responseType: 'blob', timeout: 15 * 60_000 });
      const filename = downloadFilename(response.headers['content-disposition'], 'novera-export.zip');
      saveBlob(response.data as Blob, filename);
      return filename;
    } catch (error) {
      // A refusal arrives as a Blob too; read it so errorMessage can show the reason.
      if (axios.isAxiosError(error) && error.response?.data instanceof Blob) {
        try {
          error.response.data = JSON.parse(await error.response.data.text());
        } catch {
          /* not JSON: keep the generic message */
        }
      }
      throw error;
    }
  }

  async getAuditLog(params: {
    action?: string;
    actor_user_id?: string;
    outcome?: 'success' | 'failure' | 'denied';
    since?: string;
    until?: string;
    limit?: number;
    cursor?: string | null;
  } = {}): Promise<{ items: AuditEvent[]; next_cursor: string | null }> {
    const response = await client.get('/organization/audit-log', {
      params: { ...params, cursor: params.cursor || undefined },
    });
    return response.data;
  }

  // ── AI model settings ─────────────────────────────────────────────────────

  async getAIProviders(): Promise<AIProvider[]> {
    const response = await client.get<{ providers: AIProvider[] }>('/ai/providers');
    return response.data.providers;
  }

  async getAISettings(): Promise<AISettings> {
    const response = await client.get<AISettings>('/organization/ai-settings');
    return response.data;
  }

  async updateAISettings(input: AISettingsInput): Promise<AISettings> {
    const response = await client.put<AISettings>('/organization/ai-settings', input);
    return response.data;
  }

  async resetAISettings(): Promise<AISettings> {
    const response = await client.delete<AISettings>('/organization/ai-settings');
    return response.data;
  }

  /** One tiny request to the model; reports a category, never provider text. */
  async testAIModel(probe: ModelProbe): Promise<ModelTestResult> {
    const response = await client.post<ModelTestResult>('/organization/ai-settings/test', probe, { timeout: 45_000 });
    return response.data;
  }

  async listProviderModels(probe: ModelProbe): Promise<{ ok: boolean; models: string[]; reason?: ProbeFailure }> {
    const response = await client.post('/organization/ai-settings/models', probe, { timeout: 30_000 });
    return response.data;
  }

  // ── Chat history ──────────────────────────────────────────────────────────

  async listConversations(options: {
    view?: ConversationListView;
    q?: string;
    cursor?: string | null;
    limit?: number;
  } = {}): Promise<ConversationPage> {
    const view = options.view ?? 'all';
    const response = await client.get<ConversationPage>('/chat/conversations', {
      params: {
        limit: options.limit ?? 30,
        cursor: options.cursor || undefined,
        q: options.q?.trim() || undefined,
        pinned: view === 'pinned' || undefined,
        archived: view === 'archived' || undefined,
        deleted: view === 'deleted' || undefined,
      },
    });
    return response.data;
  }

  /** Most recent conversations (first page), for menus and the command palette. */
  async getConversations(limit: number = 10): Promise<ConversationSummary[]> {
    return (await this.listConversations({ limit })).items;
  }

  async getConversationStats(): Promise<ConversationStats> {
    const response = await client.get<ConversationStats>('/chat/conversations/stats');
    return response.data;
  }

  async getConversation(
    conversationId: string,
    options: { before?: number; limit?: number } = {}
  ): Promise<ConversationDetail> {
    const response = await client.get<ConversationDetail>(`/chat/conversations/${conversationId}`, {
      params: { before: options.before, limit: options.limit },
    });
    return response.data;
  }

  async updateConversation(
    conversationId: string,
    patch: { title?: string; is_pinned?: boolean; is_archived?: boolean }
  ): Promise<ConversationSummary> {
    const response = await client.patch<ConversationSummary>(
      `/chat/conversations/${conversationId}`,
      patch
    );
    return response.data;
  }

  /** Soft delete; restorable for the retention window. */
  async deleteConversation(
    conversationId: string
  ): Promise<{ conversation_id: string; restorable_until: string | null }> {
    const response = await client.delete(`/chat/conversations/${conversationId}`);
    return response.data;
  }

  async bulkDeleteConversations(ids: string[]): Promise<{ deleted: number }> {
    const response = await client.post('/chat/conversations/bulk-delete', { ids });
    return response.data;
  }

  async restoreConversation(conversationId: string): Promise<ConversationSummary> {
    const response = await client.post<ConversationSummary>(
      `/chat/conversations/${conversationId}/restore`
    );
    return response.data;
  }

  /** Irreversible; only allowed for conversations already in Recently deleted. */
  async deleteConversationPermanently(conversationId: string): Promise<void> {
    await client.delete(`/chat/conversations/${conversationId}/permanent`);
  }

  async exportConversationFile(
    conversationId: string,
    format: 'markdown' | 'pdf' | 'json'
  ): Promise<{ blob: Blob; filename: string }> {
    const response = await client.get(`/chat/conversations/${conversationId}/export`, {
      params: { format },
      responseType: 'blob',
    });
    const extension = format === 'markdown' ? 'md' : format;
    return {
      blob: response.data as Blob,
      filename: downloadFilename(
        response.headers['content-disposition'],
        `conversation_${conversationId.slice(0, 8)}.${extension}`
      ),
    };
  }

  /** Download a conversation export straight to the user's machine. */
  async downloadConversation(conversationId: string, format: 'markdown' | 'pdf' | 'json'): Promise<void> {
    const { blob, filename } = await this.exportConversationFile(conversationId, format);
    saveBlob(blob, filename);
  }

  /** Download chosen messages (by stable sequence number) of a conversation. */
  async downloadSelectedMessages(
    conversationId: string,
    sequences: number[],
    format: 'markdown' | 'pdf' | 'json'
  ): Promise<void> {
    const response = await client.post(
      `/chat/conversations/${conversationId}/export-selected`,
      { message_sequences: sequences, format },
      { responseType: 'blob' }
    );
    const extension = format === 'markdown' ? 'md' : format;
    const body = format === 'json'
      ? new Blob([await (response.data as Blob).text()], { type: 'application/json' })
      : (response.data as Blob);
    saveBlob(body, downloadFilename(
      response.headers['content-disposition'],
      `conversation_${conversationId.slice(0, 8)}_selection.${extension}`
    ));
  }

  /** @deprecated use downloadConversation; kept for existing callers. */
  async exportConversation(conversationId: string, format: 'markdown' | 'pdf' | 'json' = 'markdown'): Promise<Blob> {
    return (await this.exportConversationFile(conversationId, format)).blob;
  }

  async exportConversationPDF(conversationId: string): Promise<Blob> {
    return this.exportConversation(conversationId, 'pdf');
  }
  /* Golden evaluation sets (administrators) */

  async listEvalSets(): Promise<EvalSetSummary[]> {
    const response = await client.get<{ sets: EvalSetSummary[] }>('/evaluation/sets');
    return response.data.sets;
  }

  async createEvalSet(body: { name?: string; target_size?: number; copy_from?: string }): Promise<EvalSetSummary> {
    const response = await client.post<EvalSetSummary>('/evaluation/sets', body);
    return response.data;
  }

  async getEvalSet(setId: string): Promise<EvalSetDetail> {
    const response = await client.get<EvalSetDetail>(`/evaluation/sets/${setId}`);
    return response.data;
  }

  async deleteEvalSet(setId: string): Promise<void> {
    await client.delete(`/evaluation/sets/${setId}`);
  }

  async startEvalDrafting(setId: string): Promise<EvalGeneration> {
    const response = await client.post<EvalGeneration>(`/evaluation/sets/${setId}/generate`);
    return response.data;
  }

  async cancelEvalDrafting(setId: string): Promise<EvalGeneration> {
    const response = await client.post<EvalGeneration>(`/evaluation/sets/${setId}/generate/cancel`);
    return response.data;
  }

  async freezeEvalSet(setId: string): Promise<EvalSetSummary> {
    const response = await client.post<EvalSetSummary>(`/evaluation/sets/${setId}/freeze`);
    return response.data;
  }

  async downloadEvalSet(setId: string): Promise<void> {
    const response = await client.get(`/evaluation/sets/${setId}/export`, { responseType: 'blob' });
    saveBlob(response.data as Blob, downloadFilename(response.headers['content-disposition'], 'golden-set.jsonl'));
  }

  async listEvalCases(setId: string, params: {
    status?: EvalCaseStatus; category?: EvalCategory; q?: string; offset?: number; limit?: number;
  } = {}): Promise<{ cases: EvalCaseSummary[]; total: number; offset: number; limit: number }> {
    const response = await client.get(`/evaluation/sets/${setId}/cases`, {
      params: { ...params, q: params.q || undefined },
    });
    return response.data;
  }

  async getEvalCase(caseId: string): Promise<EvalCaseDetail> {
    const response = await client.get<EvalCaseDetail>(`/evaluation/cases/${caseId}`);
    return response.data;
  }

  async updateEvalCase(caseId: string, body: EvalCaseUpdate): Promise<EvalCaseDetail> {
    const response = await client.patch<EvalCaseDetail>(`/evaluation/cases/${caseId}`, body);
    return response.data;
  }
}

export const api = new APIService();
export default api;
