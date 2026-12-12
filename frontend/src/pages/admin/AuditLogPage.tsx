import api from '../../services/api';
import AuditTrail, { type AuditCategory, type AuditLoader } from '../../components/audit/AuditTrail';
import { PageHeader } from '../../ui';

const CATEGORIES: AuditCategory[] = [
  { value: '', label: 'All activity' },
  { value: 'auth.', label: 'Sign-in & passwords' },
  { value: 'user.', label: 'Members' },
  { value: 'invitation.', label: 'Invitations' },
  { value: 'document.', label: 'Documents' },
  { value: 'chunk.', label: 'Chunk edits' },
  { value: 'ai_settings.', label: 'AI models' },
  { value: 'organization.', label: 'Organization' },
  { value: 'quota.', label: 'Plan limits' },
  { value: 'access.', label: 'Access denied' },
  { value: 'evaluation.', label: 'Answer quality' },
  { value: 'support.', label: 'Support access' },
];

// Stable across renders: the list reloads only when a filter changes.
const loadOwnLog: AuditLoader = (query) => api.getAuditLog(query);

export default function AuditLogPage() {
  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Administration"
        title="Audit log"
        description="Who did what, and when. Entries cannot be edited or deleted. Passwords and keys are never recorded. Changes Novera’s staff make to your organization, including during support access, appear here too."
      />
      <AuditTrail
        className="mt-8"
        load={loadOwnLog}
        categories={CATEGORIES}
        emptyHint="Sign-ins, member changes, uploads and settings changes appear here."
      />
    </div>
  );
}
