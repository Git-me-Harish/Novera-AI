import { useState } from 'react';
import { errorMessage } from '../../services/api';
import knowledgeApi, { type KnowledgeBase, type KnowledgeGroup } from '../../services/knowledge';
import { Button, Checkbox, Field, Input, Modal, Notice, Switch, Textarea } from '../../ui';
import { toast } from '../../utils/toast';

const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

/**
 * Create or edit a knowledge base: its name, whether everyone may read it,
 * and otherwise which groups may. Owners and administrators always read
 * every base, so the choices here only ever restrict members.
 */
export default function BaseEditor({
  base,
  groups,
  onClose,
  onSaved,
}: {
  /** The base to edit; omitted to create one. */
  base?: KnowledgeBase;
  groups: KnowledgeGroup[];
  onClose: () => void;
  onSaved: (base: KnowledgeBase) => void;
}) {
  const [name, setName] = useState(base?.name ?? '');
  const [description, setDescription] = useState(base?.description ?? '');
  const [open, setOpen] = useState(base?.open_to_organization ?? false);
  const [groupIds, setGroupIds] = useState<string[]>(base?.group_ids ?? []);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const general = Boolean(base?.is_default);

  const toggle = (id: string, on: boolean) =>
    setGroupIds((prev) => (on ? [...prev, id] : prev.filter((g) => g !== id)));

  const save = async () => {
    const trimmed = name.trim();
    if (!trimmed) return setError('Give the knowledge base a name.');
    setSaving(true);
    setError(null);
    try {
      const fields = { name: trimmed, description: description.trim() || null, open_to_organization: open };
      let saved = base
        ? await knowledgeApi.updateBase(base.id, fields)
        : await knowledgeApi.createBase(fields);
      if (!sameSet(saved.group_ids, groupIds)) saved = await knowledgeApi.setBaseGroups(saved.id, groupIds);
      toast.success(base ? `“${saved.name}” saved` : `“${saved.name}” created`);
      onSaved(saved);
    } catch (err) {
      setError(errorMessage(err, 'Could not save the knowledge base'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      dismissible={!saving}
      title={base ? `Edit ${base.name}` : 'New knowledge base'}
      description="Owners and administrators read every knowledge base. These settings decide what members’ answers may draw on."
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button onClick={save} loading={saving}>{base ? 'Save' : 'Create'}</Button>
        </>
      }
    >
      <form className="space-y-5" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <Field label="Name">
          <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required autoFocus disabled={saving} />
        </Field>
        <Field label="Description" optional hint="Helps administrators pick the right base when uploading.">
          <Textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} maxLength={2000} disabled={saving} />
        </Field>
        <Switch
          checked={open}
          onChange={setOpen}
          disabled={saving || general}
          label="Everyone in the organization can read it"
          description={general
            ? 'The General knowledge base is always open to everyone.'
            : 'When off, only the groups chosen below (and owners and administrators) can read it.'}
        />
        <fieldset disabled={saving || open} className="space-y-3">
          <legend className="text-caption font-medium text-ink">Groups that can read it</legend>
          {open ? (
            <p className="text-caption text-ink-muted">Everyone can read it already, so groups make no difference while it is open.</p>
          ) : groups.length === 0 ? (
            <Notice tone="info">No groups yet. Create one on the Groups tab, then come back to grant it this base.</Notice>
          ) : (
            <div className="max-h-56 space-y-3 overflow-y-auto rounded-sm border border-border p-4">
              {groups.map((group) => (
                <Checkbox
                  key={group.id}
                  label={group.name}
                  description={`${group.members.length} ${group.members.length === 1 ? 'person' : 'people'}`}
                  checked={groupIds.includes(group.id)}
                  onChange={(e) => toggle(group.id, e.target.checked)}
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
