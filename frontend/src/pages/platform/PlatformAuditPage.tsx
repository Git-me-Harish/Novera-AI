import { Link } from 'react-router-dom';
import type { AuditEvent } from '../../services/api';
import platformApi from '../../services/platform';
import AuditTrail, { type AuditCategory, type AuditLoader } from '../../components/audit/AuditTrail';
import { PageHeader } from '../../ui';

const CATEGORIES: AuditCategory[] = [
  { value: '', label: 'All activity' },
  { value: 'organization.', label: 'Organizations' },
  { value: 'invitation.', label: 'Owner invitations' },
  { value: 'platform.', label: 'Staff & roles' },
  { value: 'support.', label: 'Support access' },
  { value: 'auth.', label: 'Staff sign-ins' },
];

// Stable across renders: the list reloads only when a filter changes.
const loadPlatformLog: AuditLoader = (query) => platformApi.auditLog(query);

/** The organization an event concerns. Deleted organizations keep their name in the event. */
function subject(event: AuditEvent) {
  const id = event.subject_organization_id;
  if (!id) return null;
  const name = typeof event.details?.name === 'string' ? event.details.name : `organization ${id.slice(0, 8)}`;
  if (event.action === 'organization.deleted') return name;
  return <Link to={`/platform/organizations/${id}`} className="text-ink underline">{name}</Link>;
}

export default function PlatformAuditPage() {
  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Platform"
        title="Audit log"
        description="Everything Novera’s staff do: organizations created, suspended or deleted, limits and owners changed, and staff roles. Entries cannot be edited or deleted. Changes to an organization are also recorded in that organization’s own log, until it is deleted."
      />
      <AuditTrail
        className="mt-8"
        load={loadPlatformLog}
        categories={CATEGORIES}
        subject={subject}
        emptyHint="Staff actions appear here."
      />
    </div>
  );
}
