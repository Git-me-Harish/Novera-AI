import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { FileText, Library, MoreHorizontal, Pencil, Plus, Trash2, Users } from 'lucide-react';
import { errorMessage } from '../../services/api';
import { useAuth } from '../../contexts/AuthContext';
import knowledgeApi, { readersLabel, type KnowledgeBase, type KnowledgeGroup } from '../../services/knowledge';
import BaseEditor from '../../components/knowledge/BaseEditor';
import GroupEditor from '../../components/knowledge/GroupEditor';
import { Badge, Button, EmptyState, IconButton, Menu, Modal, Notice, PageHeader, Skeleton, Tabs, type MenuItem } from '../../ui';
import { toast } from '../../utils/toast';

type View = 'bases' | 'groups';
type Editing = { kind: 'base'; base?: KnowledgeBase } | { kind: 'group'; group?: KnowledgeGroup } | null;
type Removing = { kind: 'base'; base: KnowledgeBase } | { kind: 'group'; group: KnowledgeGroup } | null;

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/**
 * Which documents each person's answers may draw on. Every document lives in
 * one knowledge base; a base is open to everyone or to the groups it grants.
 * Owners and administrators always read every base.
 */
export default function KnowledgeAccessPage() {
  // Support sessions never manage access, at any level.
  const allowed = useAuth().can('knowledge_bases.manage');
  const [params, setParams] = useSearchParams();
  const view: View = params.get('tab') === 'groups' ? 'groups' : 'bases';
  const navigate = useNavigate();
  const [bases, setBases] = useState<KnowledgeBase[] | null>(null);
  const [groups, setGroups] = useState<KnowledgeGroup[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Editing>(null);
  const [removing, setRemoving] = useState<Removing>(null);
  const [working, setWorking] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [b, g] = await Promise.all([knowledgeApi.bases(), knowledgeApi.groups()]);
      setBases(b);
      setGroups(g);
    } catch (err) {
      setError(errorMessage(err, 'Could not load knowledge bases'));
    }
  }, []);
  useEffect(() => { if (allowed) load(); }, [load, allowed]);

  const setView = (next: View) => setParams(next === 'groups' ? { tab: 'groups' } : {}, { replace: true });

  const basesOf = useMemo(() => {
    const names: Record<string, string[]> = {};
    for (const base of bases ?? []) for (const id of base.group_ids) (names[id] ??= []).push(base.name);
    return names;
  }, [bases]);

  const remove = async () => {
    if (!removing) return;
    setWorking(true);
    try {
      if (removing.kind === 'base') {
        await knowledgeApi.deleteBase(removing.base.id);
        toast.success(`“${removing.base.name}” deleted`);
      } else {
        await knowledgeApi.deleteGroup(removing.group.id);
        toast.success(`“${removing.group.name}” deleted`);
      }
      setRemoving(null);
      await load();
    } catch (err) {
      toast.error(errorMessage(err, 'Could not delete it'));
    } finally {
      setWorking(false);
    }
  };

  const baseMenu = (base: KnowledgeBase): MenuItem[] => [
    { label: 'Edit', icon: <Pencil className="h-4 w-4" />, onSelect: () => setEditing({ kind: 'base', base }) },
    { label: 'View documents', icon: <FileText className="h-4 w-4" />, onSelect: () => navigate(`/documents?base=${base.id}`) },
    ...(base.is_default ? [] : [{
      label: 'Delete', icon: <Trash2 className="h-4 w-4" />, danger: true, separated: true,
      onSelect: () => setRemoving({ kind: 'base', base }),
    }]),
  ];

  const groupMenu = (group: KnowledgeGroup): MenuItem[] => [
    { label: 'Edit', icon: <Pencil className="h-4 w-4" />, onSelect: () => setEditing({ kind: 'group', group }) },
    { label: 'Delete', icon: <Trash2 className="h-4 w-4" />, danger: true, separated: true, onSelect: () => setRemoving({ kind: 'group', group }) },
  ];

  const blocked = removing?.kind === 'base' && removing.base.document_count > 0;

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Administration"
        title="Knowledge access"
        description="Which documents each person’s answers may draw on. Every document belongs to one knowledge base. A base is open to everyone, or only to the groups you choose. Owners and administrators always read every base."
        actions={!allowed ? undefined : view === 'bases'
          ? <Button leading={<Plus className="h-4 w-4" />} onClick={() => setEditing({ kind: 'base' })} disabled={bases === null}>New knowledge base</Button>
          : <Button leading={<Plus className="h-4 w-4" />} onClick={() => setEditing({ kind: 'group' })} disabled={bases === null}>New group</Button>}
      />

      <div className="mt-8">
        <Tabs
          label="Knowledge bases and groups"
          idPrefix="knowledge"
          value={view}
          onChange={setView}
          items={[
            { id: 'bases', label: 'Knowledge bases', count: bases?.length },
            { id: 'groups', label: 'Groups', count: bases ? groups.length : undefined },
          ]}
        />
      </div>

      <div className="mt-6" role="tabpanel" id={`knowledge-panel-${view}`} aria-labelledby={`knowledge-tab-${view}`}>
        {!allowed ? (
          <Notice tone="warning">Only the organization’s owners and administrators decide who reads which documents.</Notice>
        ) : error ? (
          <Notice tone="error" action={<Button size="sm" variant="outline" onClick={load}>Try again</Button>}>{error}</Notice>
        ) : bases === null ? (
          <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-20" />)}</div>
        ) : view === 'bases' ? (
          <ul className="divide-y divide-border rounded-md border border-border bg-canvas">
            {bases.map((base) => (
              <li key={base.id} className="flex items-start gap-3 px-4 py-4 sm:gap-4 sm:px-5">
                <Library className="mt-0.5 h-5 w-5 shrink-0 text-ink-muted" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="truncate font-medium text-ink">{base.name}</span>
                    {base.is_default && <Badge tone="outline">Default</Badge>}
                  </p>
                  {base.description && <p className="mt-1 text-caption text-ink-muted text-pretty">{base.description}</p>}
                  <p className="mt-1.5 flex flex-wrap gap-x-2 gap-y-1 text-caption text-ink-muted">
                    <span><span className="text-ink">Read by:</span> {readersLabel(base, groups)}</span>
                    <span aria-hidden>·</span>
                    <Link to={`/documents?base=${base.id}`} className="text-link hover:underline">{plural(base.document_count, 'document')}</Link>
                  </p>
                </div>
                <Menu
                  label={`Actions for ${base.name}`}
                  items={baseMenu(base)}
                  trigger={(props) => (
                    <IconButton {...props} label={`Actions for ${base.name}`}>
                      <MoreHorizontal className="h-5 w-5" />
                    </IconButton>
                  )}
                />
              </li>
            ))}
          </ul>
        ) : groups.length === 0 ? (
          <EmptyState
            icon={<Users className="h-8 w-8" />}
            title="No groups yet"
            action={<Button leading={<Plus className="h-4 w-4" />} onClick={() => setEditing({ kind: 'group' })}>New group</Button>}
          >
            A group is a set of members, such as a team or a branch. Grant it a knowledge base and its members can ask about those documents.
          </EmptyState>
        ) : (
          <ul className="divide-y divide-border rounded-md border border-border bg-canvas">
            {groups.map((group) => {
              const opens = basesOf[group.id] ?? [];
              return (
                <li key={group.id} className="flex items-start gap-3 px-4 py-4 sm:gap-4 sm:px-5">
                  <Users className="mt-0.5 h-5 w-5 shrink-0 text-ink-muted" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium text-ink">{group.name}</p>
                    {group.description && <p className="mt-1 text-caption text-ink-muted text-pretty">{group.description}</p>}
                    <p className="mt-1.5 text-caption text-ink-muted">
                      {plural(group.members.length, 'person', 'people')}
                      {' · '}
                      {opens.length ? <>Opens {opens.join(', ')}</> : 'Opens no knowledge base yet'}
                    </p>
                  </div>
                  <Menu
                    label={`Actions for ${group.name}`}
                    items={groupMenu(group)}
                    trigger={(props) => (
                      <IconButton {...props} label={`Actions for ${group.name}`}>
                        <MoreHorizontal className="h-5 w-5" />
                      </IconButton>
                    )}
                  />
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {editing?.kind === 'base' && (
        <BaseEditor
          base={editing.base}
          groups={groups}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); void load(); }}
        />
      )}
      {editing?.kind === 'group' && (
        <GroupEditor
          group={editing.group}
          baseNames={editing.group ? basesOf[editing.group.id] ?? [] : []}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); void load(); }}
        />
      )}

      <Modal
        open={removing !== null}
        onClose={() => !working && setRemoving(null)}
        dismissible={!working}
        size="sm"
        title={blocked ? 'Move its documents first' : removing?.kind === 'group' ? 'Delete group?' : 'Delete knowledge base?'}
        description={
          removing?.kind === 'base'
            ? blocked
              ? `“${removing.base.name}” still holds ${plural(removing.base.document_count, 'document')}. Move them to another knowledge base, or delete them, and then delete the base.`
              : `“${removing.base.name}” is empty. Groups granted it lose nothing else.`
            : removing
              ? `Its ${plural(removing.group.members.length, 'member')} lose the knowledge bases they could read only through “${removing.group.name}”, and stop seeing earlier answers that used them.`
              : undefined
        }
        footer={blocked && removing?.kind === 'base' ? (
          <>
            <Button variant="ghost" onClick={() => setRemoving(null)}>Close</Button>
            <Button onClick={() => navigate(`/documents?base=${removing.base.id}`)}>View documents</Button>
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={() => setRemoving(null)} disabled={working}>Cancel</Button>
            <Button variant="danger" loading={working} onClick={remove}>Delete</Button>
          </>
        )}
      />
    </div>
  );
}
