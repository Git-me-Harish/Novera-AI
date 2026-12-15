import { Link, useNavigate } from 'react-router-dom';
import { FileText, FolderInput, MoreHorizontal, Pencil, Trash2 } from 'lucide-react';
import { formatDistanceToNow } from 'date-fns';
import type { Document } from '../../services/api';
import { Badge, IconButton, Menu, Spinner, type BadgeTone, type MenuItem } from '../../ui';

const STATUS: Record<string, { label: string; tone: BadgeTone }> = {
  completed: { label: 'Ready', tone: 'success' },
  processing: { label: 'Indexing', tone: 'warning' },
  pending: { label: 'Queued', tone: 'neutral' },
  failed: { label: 'Failed', tone: 'error' },
};

/**
 * One document row. Ready documents open the chunk editor; others show
 * their status only. Delete is offered to administrators, and moving to
 * another knowledge base to those who decide access.
 */
export default function DocumentCard({
  document: doc,
  onDelete,
  canManage,
  baseName,
  onMove,
  selected,
  onSelect,
}: {
  document: Document;
  onDelete: (doc: Document) => void;
  canManage: boolean;
  /** Shown once the organization has more than one knowledge base. */
  baseName?: string;
  onMove?: (doc: Document) => void;
  /** Set (with ``onSelect``) when rows can be chosen for a bulk move. */
  selected?: boolean;
  onSelect?: (doc: Document, selected: boolean) => void;
}) {
  const navigate = useNavigate();
  const status = STATUS[doc.status] ?? { label: doc.status, tone: 'neutral' as const };
  const ready = doc.status === 'completed';
  const busy = doc.status === 'processing' || doc.status === 'pending';

  const name = (
    <span className="flex min-w-0 items-center gap-3">
      <FileText className="h-5 w-5 shrink-0 text-ink-muted" aria-hidden />
      <span className="truncate font-medium" title={doc.filename}>{doc.filename}</span>
    </span>
  );
  const details = [
    doc.department,
    ready && doc.total_pages > 0 ? `${doc.total_pages} page${doc.total_pages === 1 ? '' : 's'}` : null,
    ready ? `${doc.total_chunks} passages` : null,
    `uploaded ${formatDistanceToNow(new Date(doc.upload_date), { addSuffix: true })}`,
  ].filter(Boolean).join(' · ');

  const actions: MenuItem[] = [
    ...(canManage && ready ? [{ label: 'Open and edit', icon: <Pencil className="h-4 w-4" />, onSelect: () => navigate(`/documents/${doc.id}/edit`) }] : []),
    ...(onMove ? [{ label: 'Move to…', icon: <FolderInput className="h-4 w-4" />, onSelect: () => onMove(doc) }] : []),
    ...(canManage ? [{ label: 'Delete', icon: <Trash2 className="h-4 w-4" />, danger: true, separated: Boolean(onMove), onSelect: () => onDelete(doc) }] : []),
  ];

  return (
    <li className={`flex items-center gap-3 px-4 py-4 transition-colors hover:bg-surface/60 sm:gap-4 sm:px-5${selected ? ' bg-surface/60' : ''}`}>
      {onSelect && (
        <input
          type="checkbox"
          checked={Boolean(selected)}
          onChange={(e) => onSelect(doc, e.target.checked)}
          aria-label={`Select ${doc.filename}`}
          className="h-[18px] w-[18px] shrink-0 cursor-pointer accent-[rgb(var(--c-primary))]"
        />
      )}
      <div className="min-w-0 flex-1">
        {ready ? <Link to={`/documents/${doc.id}/edit`} className="text-ink hover:underline">{name}</Link> : <span className="text-ink">{name}</span>}
        <p className="mt-1.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 pl-8 text-caption text-ink-muted">
          {baseName && (
            <Badge tone="outline" className="max-w-[12rem]">
              <span className="sr-only">Knowledge base: </span>
              <span className="truncate">{baseName}</span>
            </Badge>
          )}
          {doc.doc_type && <span className="rounded-xs bg-surface px-1.5 font-mono text-label uppercase text-ink">{doc.doc_type}</span>}
          <span className="min-w-0">{details}</span>
        </p>
      </div>
      <Badge tone={status.tone} className="shrink-0">
        {busy && <Spinner className="h-3 w-3" />}
        {status.label}
      </Badge>
      {actions.length > 0 ? (
        <Menu
          label={`Actions for ${doc.filename}`}
          items={actions}
          trigger={(props) => (
            <IconButton {...props} label={`Actions for ${doc.filename}`}>
              <MoreHorizontal className="h-5 w-5" />
            </IconButton>
          )}
        />
      ) : (
        <span className="w-10" aria-hidden />
      )}
    </li>
  );
}
