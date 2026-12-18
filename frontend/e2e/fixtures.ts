/**
 * Deterministic API fixtures for one fictional organization ("Acme Lending").
 * Invented content only: this file is public and must never contain customer
 * documents or real people.
 */
export const NOW = '2026-11-20T10:00:00.000Z';
const ago = (hours: number) => new Date(Date.parse(NOW) - hours * 3_600_000).toISOString();

export const ORG_ID = '00000000-0000-4000-8000-000000000001';
/** A second, fictional organization for people who belong to two. */
export const OTHER_ORG_ID = '00000000-0000-4000-8000-000000000002';
export const ORGANIZATIONS = {
  acme: { id: ORG_ID, name: 'acme-lending', display_name: 'Acme Lending' },
  river: { id: OTHER_ORG_ID, name: 'riverside-credit', display_name: 'Riverside Credit' },
};

/** Mirrors app.core.permissions: what an owner and a member may do. */
export const OWNER_PERMISSIONS = [
  'account.self', 'audit.read', 'chat.use', 'conversations.own', 'documents.read', 'documents.write', 'evaluation.manage',
  'evaluation.read', 'knowledge_bases.manage', 'members.invite', 'members.manage', 'members.read', 'organization.delete',
  'organization.export', 'roles.assign', 'settings.ai', 'settings.ai.read', 'settings.branding', 'settings.branding.read',
  'support.approve', 'usage.read',
];
export const MEMBER_PERMISSIONS = ['account.self', 'chat.use', 'conversations.own'];
const SUPPORT_VIEW = ['account.self', 'audit.read', 'documents.read', 'evaluation.read', 'members.read', 'settings.ai.read', 'settings.branding.read', 'usage.read'];
/** Mirrors app.core.permissions.SUPPORT_LEVEL_PERMISSIONS. */
export const SUPPORT_PERMISSIONS = {
  view: SUPPORT_VIEW,
  edit: [...SUPPORT_VIEW, 'documents.write', 'evaluation.manage', 'settings.ai', 'settings.branding'],
};

export const USERS = {
  admin: {
    id: '00000000-0000-4000-8000-0000000000a1', email: 'maya.rao@acme.example', username: 'maya', full_name: 'Maya Rao',
    avatar_url: null, role: 'org_admin', is_active: true, is_verified: true, preferences: {}, metadata: {},
    organization_id: ORG_ID, created_at: ago(24 * 200), permissions: OWNER_PERMISSIONS,
  },
  member: {
    id: '00000000-0000-4000-8000-0000000000b2', email: 'arjun.mehta@acme.example', username: 'arjun', full_name: 'Arjun Mehta',
    avatar_url: null, role: 'user', is_active: true, is_verified: true, preferences: {}, metadata: {},
    organization_id: ORG_ID, created_at: ago(24 * 90), permissions: MEMBER_PERMISSIONS,
  },
  platform: {
    id: '00000000-0000-4000-8000-0000000000c3', email: 'ops@novera.example', username: 'ops', full_name: 'Platform Ops',
    avatar_url: null, role: 'platform', is_active: true, is_verified: true, preferences: {}, metadata: {},
    organization_id: null, created_at: ago(24 * 30), platform_roles: ['platform_owner'] as string[], permissions: [] as string[],
  },
};

export const DOCUMENTS = [
  { id: 'doc-policy', filename: 'Lending Policy 2026.pdf', doc_type: 'policy', department: 'Credit', total_pages: 42, total_chunks: 118, status: 'completed', upload_date: ago(24 * 12), processed_date: ago(24 * 12) },
  { id: 'doc-handbook', filename: 'Field Officer Handbook.docx', doc_type: 'handbook', department: 'Operations', total_pages: 0, total_chunks: 76, status: 'completed', upload_date: ago(24 * 30), processed_date: ago(24 * 30) },
  { id: 'doc-rates', filename: 'Interest Rate Schedule.xlsx', doc_type: 'pricing', department: 'Finance', total_pages: 0, total_chunks: 12, status: 'completed', upload_date: ago(24 * 3), processed_date: ago(24 * 3) },
  { id: 'doc-faq', filename: 'Borrower FAQ.md', doc_type: 'faq', department: null, total_pages: 0, total_chunks: 54, status: 'processing', upload_date: ago(0.2), processed_date: null },
  { id: 'doc-scan', filename: 'Signed Board Minutes.pdf', doc_type: 'governance', department: 'Board', total_pages: 6, total_chunks: 0, status: 'failed', upload_date: ago(5), processed_date: null },
];

export const CONVERSATIONS = [
  { id: 'conv-1', title: 'Collateral rules for group loans', title_source: 'auto', is_pinned: true, is_archived: false, message_count: 6, last_message_at: ago(2), created_at: ago(30), updated_at: ago(2), deleted_at: null, preview: 'Group loans need no physical collateral; members guarantee each other…', snippet: null },
  { id: 'conv-2', title: 'Late payment follow-up timeline', title_source: 'auto', is_pinned: false, is_archived: false, message_count: 4, last_message_at: ago(20), created_at: ago(22), updated_at: ago(20), deleted_at: null, preview: 'Field officers contact the borrower within two working days…', snippet: null },
  { id: 'conv-3', title: 'Processing fee on gold loans', title_source: 'user', is_pinned: false, is_archived: false, message_count: 2, last_message_at: ago(50), created_at: ago(50), updated_at: ago(50), deleted_at: null, preview: 'The processing fee is 1% of the sanctioned amount…', snippet: null },
];

export const SOURCES = [
  {
    document: 'Lending Policy 2026.pdf', document_id: 'doc-policy', page: 14, section: 'Group lending › Collateral', chunk_id: 'chunk-14',
    excerpt: 'Joint liability group loans are sanctioned without physical collateral. Each member guarantees the repayment of every other member of the group, and the group meets weekly at the centre.',
  },
  {
    document: 'Field Officer Handbook.docx', document_id: 'doc-handbook', page: null, section: 'Centre meetings › Attendance', chunk_id: 'chunk-31',
    excerpt: 'Attendance is recorded at the start of every centre meeting. A member absent twice in a row is visited at home before the next disbursement.',
  },
];

export const ANSWER = [
  'Group loans under the joint liability model need **no physical collateral** [1]. Instead, every member guarantees the repayment of the others, and the group meets every week at the centre [1].',
  '',
  'Two attendance rules apply:',
  '',
  '- Attendance is recorded at the start of each centre meeting [2].',
  '- A member absent twice in a row is visited at home before the next disbursement [2].',
].join('\n');

/** Every statement checked against its cited passage (the normal case). */
export const GROUNDED = { verdict: 'grounded', facts: 4, supported: 4, doubtful: 0, removed: 0, partial: false, sources_checked: 2, verifier: null };

export const MESSAGES = [
  { id: 'm1', sequence: 1, role: 'user', content: 'What collateral do we need for a group loan?', timestamp: ago(2.1), metadata: {} },
  { id: 'm2', sequence: 2, role: 'assistant', content: ANSWER, timestamp: ago(2), metadata: { sources: SOURCES, confidence: 'high', citations: [], grounding: GROUNDED } },
];

export const CHUNKS = Array.from({ length: 8 }).map((_, i) => ({
  id: `chunk-${i + 1}`, document_id: 'doc-policy', chunk_index: i,
  content: `Section ${i + 1}. Joint liability group loans are sanctioned without physical collateral. Members guarantee each other's repayments and meet weekly at the centre, where attendance is recorded and collections are made.`,
  chunk_type: i === 3 ? 'table' : 'text', page_numbers: [i + 1, i + 2], section_title: i % 2 ? 'Group lending › Collateral' : 'Group lending › Eligibility',
  token_count: 180 + i * 7, title: i < 5 ? `Collateral rule ${i + 1}` : null, is_edited: i === 2, edited_at: i === 2 ? ago(48) : null,
  edited_by: i === 2 ? USERS.admin.id : null, edit_count: i === 2 ? 1 : 0, metadata: {},
}));

export const MEMBERS = [
  { ...USERS.admin, last_login: ago(1), document_count: 4 },
  { ...USERS.member, last_login: ago(30), document_count: 0 },
  { id: 'u3', email: 'li.wei@acme.example', username: 'liwei', full_name: 'Li Wei', role: 'admin', is_active: true, is_verified: true, created_at: ago(24 * 40), last_login: ago(72), document_count: 1 },
  { id: 'u4', email: 'sofia.costa@acme.example', username: 'sofia', full_name: 'Sofia Costa', role: 'user', is_active: false, is_verified: true, created_at: ago(24 * 120), last_login: ago(24 * 60), document_count: 0 },
  { id: 'u5', email: 'kwame.boateng@acme.example', username: 'kwame', full_name: null, role: 'user', is_active: true, is_verified: false, created_at: ago(24 * 2), last_login: null, document_count: 0 },
];

export const INVITATIONS = [
  { id: 'inv-1', email: 'new.analyst@acme.example', role: 'user', status: 'pending', created_at: ago(26), expires_at: ago(-24 * 6), accepted_at: null, revoked_at: null, invited_by: USERS.admin.id },
];

export const USAGE = {
  organization_id: ORG_ID, status: 'active',
  quotas: {
    users: { limit: 25, used: 5, remaining: 20, percent: 20 },
    documents: { limit: 100, used: 86, remaining: 14, percent: 86 },
    storage_bytes: { limit: 5 * 1024 ** 3, used: 1.2 * 1024 ** 3, remaining: 3.8 * 1024 ** 3, percent: 24 },
    pending_invitations: 1,
  },
  rate_limits: { chat_per_minute: 600, upload_per_minute: 60, api_per_minute: 3000, chat_messages_per_day: 0, chat_concurrent: 10 },
};

export const AUDIT = [
  { id: 'a1', created_at: ago(1), organization_id: ORG_ID, actor_user_id: USERS.admin.id, actor_email: USERS.admin.email, actor_role: 'org_admin', action: 'organization.branding_updated', outcome: 'success', target_type: 'organization', target_id: ORG_ID, ip_address: '203.0.113.7', user_agent: 'Mozilla/5.0', request_id: 'req-1', details: { fields: ['custom_settings'] } },
  { id: 'a2', created_at: ago(3), organization_id: ORG_ID, actor_user_id: USERS.admin.id, actor_email: USERS.admin.email, actor_role: 'org_admin', action: 'document.uploaded', outcome: 'success', target_type: 'document', target_id: 'doc-rates', ip_address: '203.0.113.7', user_agent: 'Mozilla/5.0', request_id: 'req-2', details: { filename: 'Interest Rate Schedule.xlsx' } },
  { id: 'a3', created_at: ago(6), organization_id: ORG_ID, actor_user_id: null, actor_email: 'unknown@acme.example', actor_role: null, action: 'auth.login_failed', outcome: 'failure', target_type: null, target_id: null, ip_address: '198.51.100.4', user_agent: 'curl/8', request_id: 'req-3', details: {} },
  { id: 'a4', created_at: ago(26), organization_id: ORG_ID, actor_user_id: USERS.admin.id, actor_email: USERS.admin.email, actor_role: 'org_admin', action: 'invitation.created', outcome: 'success', target_type: 'invitation', target_id: 'inv-1', ip_address: '203.0.113.7', user_agent: 'Mozilla/5.0', request_id: 'req-4', details: { email: 'new.analyst@acme.example', role: 'user' } },
];

export const AI_PROVIDERS = [
  { id: 'gemini', label: 'Google Gemini', capabilities: ['chat', 'embedding'], default_base_url: 'https://generativelanguage.googleapis.com/v1beta', requires_api_key: true, requires_base_url: false, note: '' },
  { id: 'anthropic', label: 'Anthropic', capabilities: ['chat'], default_base_url: 'https://api.anthropic.com/v1', requires_api_key: true, requires_base_url: false, note: '' },
  { id: 'openai', label: 'OpenAI', capabilities: ['chat', 'embedding'], default_base_url: 'https://api.openai.com/v1', requires_api_key: true, requires_base_url: false, note: '' },
  { id: 'ollama', label: 'Ollama (self-hosted)', capabilities: ['chat', 'embedding'], default_base_url: null, requires_api_key: false, requires_base_url: true, note: 'Your own server; private addresses need platform approval.' },
];

export const AI_SETTINGS = {
  organization_id: ORG_ID, chat: null, temperature: null, max_response_tokens: null, allow_platform_fallback: true,
  effective_chat_models: ['gemini:gemini-2.5-flash'],
  platform_defaults: { chat: 'gemini:gemini-2.5-flash', temperature: 0.1, max_response_tokens: 2500, embedding: 'cohere:embed-v4.0', embedding_dimensions: 1536, rerank: 'cohere:rerank-english-v3.0' },
};

export function customization(theme?: unknown) {
  return {
    branding: { app_name: 'Acme Assist', app_tagline: 'Policy answers your field teams can verify.', logo_url: null, logo_dark_url: null, favicon_url: null },
    advanced: { custom_settings: theme ? { theme } : {} },
  };
}
