import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { FileText, FolderInput, Search, Upload, X } from 'lucide-react';
import api, { errorMessage, type Document } from '../services/api';
import knowledgeApi, { MAX_MOVE, type KnowledgeBase, type KnowledgeGroup } from '../services/knowledge';
import { useAuth } from '../contexts/AuthContext';
import UploadModal from '../components/documents/UploadModal';
import DocumentCard from '../components/documents/DocumentCard';
import MoveDocumentsModal from '../components/knowledge/MoveDocumentsModal';
import { Button, Checkbox, EmptyState, IconButton, Input, Modal, Notice, PageHeader, Pagination, Select, Skeleton, Tabs } from '../ui';
import { toast } from '../utils/toast';

type StatusFilter = 'all' | 'completed' | 'processing' | 'failed';
const POLL_MS = 4000;
const PAGE_SIZE = 20;

export default function DocumentsPage() {
  const { can } = useAuth();
  // Administrators, and support sessions with edit access; view-only support reads.
  const canWrite = can('documents.write');
  // Moving a document changes who can read it: owners and administrators only.
  const canMove = can('knowledge_bases.manage');
  const [params, setParams] = useSearchParams();
  const base = params.get('base') ?? 'all';
  const [bases, setBases] = useState<KnowledgeBase[]>([]);
  const [groups, setGroups] = useState<KnowledgeGroup[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [moving, setMoving] = useState<Document[] | null>(null);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [status, setStatus] = useState<StatusFilter>('all');
  const [type, setType] = useState('all');
  const [query, setQuery] = useState('');
  const [uploading, setUploading] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<Document | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [page, setPage] = useState(1);
  const poll = useRef<number | null>(null);

  // One list for the whole organization; status/type/search filter locally so
  // the counts on the tabs always describe the same data set.
  const load = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setLoadError(null);
    }
    try {
      setDocuments(await api.listEveryDocument());
    } catch (error) {
      if (!silent) setLoadError(errorMessage(error, 'Could not load documents'));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // Knowledge bases are only shown once there is more than one.
  const loadBases = useCallback(async () => {
    try {
      const [b, g] = await Promise.all([knowledgeApi.bases(), canMove ? knowledgeApi.groups() : Promise.resolve([])]);
      setBases(b);
      setGroups(g);
    } catch {
      setBases([]);
    }
  }, [canMove]);
  useEffect(() => { loadBases(); }, [loadBases]);
  const several = bases.length > 1;
  const baseName = useMemo(() => Object.fromEntries(bases.map((b) => [b.id, b.name])), [bases]);
  const setBase = (next: string) => {
    const copy = new URLSearchParams(params);
    if (next === 'all') copy.delete('base'); else copy.set('base', next);
    setParams(copy, { replace: true });
  };

  // Poll only while something is still being indexed, and not in background tabs.
  const indexing = documents.some((d) => d.status === 'processing' || d.status === 'pending');
  useEffect(() => {
    if (!indexing) return;
    poll.current = window.setInterval(() => {
      if (document.visibilityState === 'visible') load(true);
    }, POLL_MS);
    return () => {
      if (poll.current) window.clearInterval(poll.current);
    };
  }, [indexing, load]);

  const types = useMemo(() => [...new Set(documents.map((d) => d.doc_type))].sort(), [documents]);
  const counts = useMemo(() => ({
    all: documents.length,
    completed: documents.filter((d) => d.status === 'completed').length,
    processing: documents.filter((d) => d.status === 'processing' || d.status === 'pending').length,
    failed: documents.filter((d) => d.status === 'failed').length,
  }), [documents]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return documents.filter((d) => {
      if (status === 'processing' && !(d.status === 'processing' || d.status === 'pending')) return false;
      if (status !== 'all' && status !== 'processing' && d.status !== status) return false;
      if (type !== 'all' && d.doc_type !== type) return false;
      if (base !== 'all' && d.knowledge_base_id !== base) return false;
      if (!q) return true;
      return [d.filename, d.doc_type, d.department ?? ''].some((v) => v.toLowerCase().includes(q));
    });
  }, [documents, status, type, query, base]);

  // A new filter starts from the first page and a fresh selection; a
  // shrinking list never leaves an empty page.
  useEffect(() => { setPage(1); setSelected(new Set()); }, [status, type, query, base]);
  const pages = Math.max(1, Math.ceil(visible.length / PAGE_SIZE));
  const current = Math.min(page, pages);
  const shown = visible.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE);

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    setDeleting(true);
    try {
      await api.deleteDocument(pendingDelete.id);
      setDocuments((prev) => prev.filter((d) => d.id !== pendingDelete.id));
      toast.success(`“${pendingDelete.filename}” deleted`);
      setPendingDelete(null);
    } catch (error) {
      toast.error(errorMessage(error, 'Could not delete the document'));
    } finally {
      setDeleting(false);
    }
  };

  const filtered = query.trim() !== '' || status !== 'all' || type !== 'all' || base !== 'all';
  const selectable = canMove && several;
  const chosen = documents.filter((d) => selected.has(d.id));
  const allShownChosen = visible.length > 0 && visible.slice(0, MAX_MOVE).every((d) => selected.has(d.id));
  const toggle = (doc: Document, on: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(doc.id); else next.delete(doc.id);
      return next;
    });

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Knowledge"
        title="Documents"
        description={
          canWrite
            ? 'The knowledge your organization’s answers are grounded in.'
            : 'The knowledge your answers are grounded in. Ask an administrator to add or remove documents.'
        }
        actions={canWrite && (
          <Button leading={<Upload className="h-4 w-4" />} onClick={() => setUploading(true)}>Upload</Button>
        )}
      />

      <div className="mt-8 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" aria-hidden />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search by name, type or department"
              aria-label="Search documents"
              className="pl-11 pr-11"
            />
            {query && (
              <IconButton label="Clear search" size="sm" onClick={() => setQuery('')} className="absolute right-2 top-1/2 -translate-y-1/2">
                <X className="h-4 w-4" />
              </IconButton>
            )}
          </div>
          {several && (
            <Select value={base} onChange={(e) => setBase(e.target.value)} aria-label="Knowledge base" className="sm:w-56">
              <option value="all">All knowledge bases</option>
              {bases.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </Select>
          )}
          {types.length > 1 && (
            <Select value={type} onChange={(e) => setType(e.target.value)} aria-label="Document type" className="sm:w-48">
              <option value="all">All types</option>
              {types.map((t) => <option key={t} value={t}>{t}</option>)}
            </Select>
          )}
        </div>
        <Tabs
          label="Document status"
          value={status}
          onChange={setStatus}
          items={[
            { id: 'all', label: 'All', count: counts.all },
            { id: 'completed', label: 'Ready', count: counts.completed },
            { id: 'processing', label: 'Indexing', count: counts.processing },
            { id: 'failed', label: 'Failed', count: counts.failed },
          ]}
        />
      </div>

      <div className="mt-4">
        {loading ? (
          <div className="space-y-2">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-16" />)}</div>
        ) : loadError ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={() => load()}>Try again</Button>}>{loadError}</Notice>
        ) : visible.length === 0 ? (
          <EmptyState
            icon={<FileText className="h-8 w-8" />}
            title={filtered ? 'No matching documents' : 'No documents yet'}
            action={!filtered && canWrite ? <Button leading={<Upload className="h-4 w-4" />} onClick={() => setUploading(true)}>Upload documents</Button> : undefined}
          >
            {filtered
              ? 'Try a different search or filter.'
              : canWrite
                ? 'Upload PDFs, Word, Excel or text files. Answers will cite them.'
                : 'Once an administrator uploads documents you can ask questions about them.'}
          </EmptyState>
        ) : (
          <>
            {counts.failed > 0 && status !== 'failed' && (
              <div className="mb-4">
                <Notice tone="warning">
                  {counts.failed} document{counts.failed === 1 ? '' : 's'} could not be processed.{' '}
                  <button type="button" className="font-medium text-link hover:underline" onClick={() => setStatus('failed')}>Review</button>
                </Notice>
              </div>
            )}
            {selectable && (
              <div className="mb-3 flex min-h-11 flex-wrap items-center gap-x-4 gap-y-2 rounded-md bg-surface px-4 py-2" aria-live="polite">
                <Checkbox
                  label={selected.size ? `${selected.size} selected` : `Select all ${Math.min(visible.length, MAX_MOVE)}`}
                  checked={allShownChosen}
                  onChange={(e) => setSelected(e.target.checked ? new Set(visible.slice(0, MAX_MOVE).map((d) => d.id)) : new Set())}
                />
                {selected.size > 0 && (
                  <div className="ml-auto flex gap-2">
                    <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Clear</Button>
                    <Button size="sm" leading={<FolderInput className="h-4 w-4" />} onClick={() => setMoving(chosen)} disabled={selected.size > MAX_MOVE}>
                      Move to…
                    </Button>
                  </div>
                )}
              </div>
            )}
            <ul className="divide-y divide-border rounded-md border border-border bg-canvas" aria-live="polite">
              {shown.map((doc) => (
                <DocumentCard
                  key={doc.id}
                  document={doc}
                  canManage={canWrite}
                  onDelete={setPendingDelete}
                  baseName={several ? baseName[doc.knowledge_base_id] : undefined}
                  onMove={selectable ? (d) => setMoving([d]) : undefined}
                  selected={selectable ? selected.has(doc.id) : undefined}
                  onSelect={selectable ? toggle : undefined}
                />
              ))}
            </ul>
            <Pagination
              className="mt-4"
              label="Document pages"
              page={current}
              pageSize={PAGE_SIZE}
              total={visible.length}
              onChange={(next) => {
                setPage(next);
                window.scrollTo({ top: 0, behavior: 'smooth' });
              }}
            />
            {filtered && (
              <p className="mt-3 text-caption text-ink-muted">{visible.length} of {documents.length} documents match</p>
            )}
          </>
        )}
      </div>

      {uploading && canWrite && (
        <UploadModal
          knownTypes={types}
          bases={bases}
          defaultBaseId={base !== 'all' ? base : undefined}
          onClose={() => setUploading(false)}
          onSuccess={() => { load(true); loadBases(); }}
        />
      )}

      {moving && (
        <MoveDocumentsModal
          documents={moving}
          bases={bases}
          groups={groups}
          onClose={() => setMoving(null)}
          onMoved={() => { setMoving(null); setSelected(new Set()); load(true); loadBases(); }}
        />
      )}

      <Modal
        open={pendingDelete !== null}
        onClose={() => !deleting && setPendingDelete(null)}
        dismissible={!deleting}
        size="sm"
        title="Delete document?"
        description={pendingDelete ? `“${pendingDelete.filename}” and its chunks will be removed for everyone in your organization. Answers will no longer cite it.` : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDelete(null)} disabled={deleting}>Cancel</Button>
            <Button variant="danger" loading={deleting} onClick={confirmDelete}>Delete</Button>
          </>
        }
      />
    </div>
  );
}
