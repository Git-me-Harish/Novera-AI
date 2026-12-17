import { useEffect, useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import api, { errorMessage, type AdminUser } from '../../services/api';
import knowledgeApi, { type KnowledgeGroup } from '../../services/knowledge';
import { ROLE_LABEL } from '../admin/roles';
import { Button, Checkbox, Field, Input, Modal, Notice, Skeleton, Textarea } from '../../ui';
import { toast } from '../../utils/toast';

const PAGE = 100;
const MAX_PEOPLE = 2000;

/** Everyone in the organization, in pages of the API's maximum size. */
export async function everyMember(): Promise<AdminUser[]> {
  const all: AdminUser[] = [];
  for (let skip = 0; skip < MAX_PEOPLE; skip += PAGE) {
    const { total, users } = await api.getUsers({ skip, limit: PAGE });
    all.push(...users);
    if (users.length < PAGE || all.length >= total) break;
  }
  return all;
}

const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

/**
 * Create or edit a group: its name and who is in it. Which knowledge bases
 * the group opens is chosen on each base, so one place decides who reads it.
 */
export default function GroupEditor({
  group,
  baseNames,
  onClose,
  onSaved,
}: {
  /** The group to edit; omitted to create one. */
  group?: KnowledgeGroup;
  /** Names of the bases this group opens, for context. */
  baseNames: string[];
  onClose: () => void;
  onSaved: (group: KnowledgeGroup) => void;
}) {
  const [name, setName] = useState(group?.name ?? '');
  const [description, setDescription] = useState(group?.description ?? '');
  const [memberIds, setMemberIds] = useState<string[]>(group?.members.map((m) => m.user_id) ?? []);
  const [people, setPeople] = useState<AdminUser[] | null>(null);
  const [query, setQuery] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    everyMember()
      .then(setPeople)
      .catch((err) => { setPeople([]); setError(errorMessage(err, 'Could not load the members list')); });
  }, []);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = (people ?? []).filter((p) => !q || [p.full_name ?? '', p.email, p.username].some((v) => v.toLowerCase().includes(q)));
    // Chosen people first, then by name.
    return list.sort((a, b) =>
      Number(memberIds.includes(b.id)) - Number(memberIds.includes(a.id))
      || (a.full_name || a.email).localeCompare(b.full_name || b.email));
  }, [people, query, memberIds]);

  const toggle = (id: string, on: boolean) =>
    setMemberIds((prev) => (on ? [...prev, id] : prev.filter((m) => m !== id)));

  const save = async () => {
    const trimmed = name.trim();
    if (!trimmed) return setError('Give the group a name.');
    setSaving(true);
    setError(null);
    try {
      const fields = { name: trimmed, description: description.trim() || null };
      let saved = group ? await knowledgeApi.updateGroup(group.id, fields) : await knowledgeApi.createGroup(fields);
      if (!sameSet(saved.members.map((m) => m.user_id), memberIds)) saved = await knowledgeApi.setGroupMembers(saved.id, memberIds);
      toast.success(group ? `“${saved.name}” saved` : `“${saved.name}” created`);
      onSaved(saved);
    } catch (err) {
      setError(errorMessage(err, 'Could not save the group'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      dismissible={!saving}
      title={group ? `Edit ${group.name}` : 'New group'}
      description={baseNames.length
        ? `Opens ${baseNames.join(', ')}. Change which bases a group opens on the Bases tab.`
        : 'A group opens nothing until a knowledge base grants it access, on the Bases tab.'}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button onClick={save} loading={saving} disabled={people === null}>{group ? 'Save' : 'Create'}</Button>
        </>
      }
    >
      <form className="space-y-5" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <Field label="Name">
          <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required autoFocus disabled={saving} />
        </Field>
        <Field label="Description" optional>
          <Textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} maxLength={2000} disabled={saving} />
        </Field>
        <fieldset disabled={saving} className="space-y-3">
          <legend className="text-caption font-medium text-ink">
            Members <span className="font-normal text-ink-muted">· {memberIds.length} chosen</span>
          </legend>
          <div className="relative">
            <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" aria-hidden />
            <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search name or email" aria-label="Search people" className="pl-11" />
          </div>
          {people === null ? (
            <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>
          ) : shown.length === 0 ? (
            <p className="text-caption text-ink-muted">{query ? 'No one matches.' : 'No members yet.'}</p>
          ) : (
            <div className="max-h-64 space-y-3 overflow-y-auto rounded-sm border border-border p-4">
              {shown.map((person) => (
                <Checkbox
                  key={person.id}
                  label={person.full_name || person.username}
                  description={person.role === 'user'
                    ? person.email
                    : `${person.email} · ${ROLE_LABEL[person.role] ?? person.role}, reads every base already`}
                  checked={memberIds.includes(person.id)}
                  onChange={(e) => toggle(person.id, e.target.checked)}
                />
              ))}
            </div>
          )}
        </fieldset>
        {error && <Notice tone="error">{error}</Notice>}
        <button type="submit" hidden aria-hidden tabIndex={-1} />
      </form>
    </Modal>
  );
}
