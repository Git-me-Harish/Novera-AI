import { useState } from 'react';
import { errorMessage, type Document } from '../../services/api';
import knowledgeApi, { readersLabel, type KnowledgeBase, type KnowledgeGroup } from '../../services/knowledge';
import { Button, Field, Modal, Notice, Select } from '../../ui';
import { toast } from '../../utils/toast';

/**
 * Move documents to another knowledge base. Who can read them changes on the
 * next question, and earlier answers built on them are hidden from anyone
 * who can no longer read them, so the dialog says who will read them next.
 */
export default function MoveDocumentsModal({
  documents,
  bases,
  groups,
  onClose,
  onMoved,
}: {
  documents: Document[];
  bases: KnowledgeBase[];
  groups: KnowledgeGroup[];
  onClose: () => void;
  onMoved: (baseId: string) => void;
}) {
  const current = new Set(documents.map((d) => d.knowledge_base_id));
  const only = current.size === 1 ? [...current][0] : null;
  const [target, setTarget] = useState(() => bases.find((b) => b.id !== only)?.id ?? bases[0]?.id ?? '');
  const [moving, setMoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chosen = bases.find((b) => b.id === target);
  const one = documents.length === 1;

  const move = async () => {
    if (!chosen) return;
    setMoving(true);
    setError(null);
    try {
      const { moved } = await knowledgeApi.moveDocuments(documents.map((d) => d.id), chosen.id);
      toast.success(moved === 0
        ? `Already in ${chosen.name}`
        : one ? `Moved to ${chosen.name}` : `${moved} document${moved === 1 ? '' : 's'} moved to ${chosen.name}`);
      onMoved(chosen.id);
    } catch (err) {
      setError(errorMessage(err, 'Could not move the documents'));
    } finally {
      setMoving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      dismissible={!moving}
      size="sm"
      title={one ? `Move “${documents[0].filename}”` : `Move ${documents.length} documents`}
      description="Who can read a document follows its knowledge base. The change applies to the next question anyone asks."
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={moving}>Cancel</Button>
          <Button onClick={move} loading={moving} disabled={!chosen || chosen.id === only}>Move</Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Knowledge base">
          <Select value={target} onChange={(e) => setTarget(e.target.value)}>
            {bases.map((b) => (
              <option key={b.id} value={b.id}>{b.id === only ? `${b.name} (current)` : b.name}</option>
            ))}
          </Select>
        </Field>
        {chosen && (
          <p className="text-caption text-ink-muted">
            <span className="font-medium text-ink">Can read it there:</span> {readersLabel(chosen, groups)}
            {!chosen.open_to_organization && chosen.group_ids.length > 0 && ', plus owners and administrators'}.
            {' '}Members who lose access stop seeing earlier answers that used {one ? 'it' : 'them'}.
          </p>
        )}
        {error && <Notice tone="error">{error}</Notice>}
      </div>
    </Modal>
  );
}
