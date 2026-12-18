import { useState } from 'react';
import { Download } from 'lucide-react';
import api, { errorMessage } from '../../services/api';
import { useAuth } from '../../contexts/AuthContext';
import { Button, Card, Notice, PageHeader, SectionHeader } from '../../ui';
import { toast } from '../../utils/toast';

/** What the ZIP holds (app/services/tenancy/export.py says the same in README.txt). */
const INCLUDED: { name: string; text: string }[] = [
  { name: 'Documents', text: 'Every original file as it was uploaded, with its details and knowledge base.' },
  { name: 'Conversations', text: 'Every member’s conversations, with all their messages.' },
  { name: 'Members', text: 'Members with their roles, and open invitations.' },
  { name: 'Knowledge access', text: 'Knowledge bases, groups and who can read what.' },
  { name: 'Answer keys', text: 'Answer keys and their questions.' },
  { name: 'Branding', text: 'Your customization settings, logos and sign-in image.' },
  { name: 'Audit log', text: 'Everything recorded in your audit log.' },
];

const EXCLUDED = 'Never included: passwords, sign-in and invitation links, AI provider keys, and search indexes (they are rebuilt from the documents).';

/**
 * The owner's copy of the organization's data. Only the owner may download
 * it (organization.export); Novera's staff cannot, not even in a support
 * session. The server allows a few a day and records each in the audit log.
 */
export default function DataExportPage() {
  const owner = useAuth().can('organization.export');
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const download = async () => {
    setWorking(true);
    setError(null);
    try {
      const filename = await api.downloadOrganizationExport();
      toast.success(`Saved ${filename}`);
    } catch (err) {
      setError(errorMessage(err, 'Could not prepare the download'));
    } finally {
      setWorking(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-10 lg:py-12">
      <PageHeader
        eyebrow="Administration"
        title="Your data"
        description="Download a copy of everything your organization keeps in Novera, as one ZIP file. It is yours to keep, move elsewhere or archive."
      />

      <div className="mt-8">
        {!owner ? (
          <Notice tone="warning">Only the organization’s owners can download its data.</Notice>
        ) : (
          <div className="space-y-8">
            <Card>
              <SectionHeader title="Download a copy" className="mb-4" />
              <p className="text-body text-ink-muted">
                Preparing the file can take a few minutes for a large library. Each download is recorded in your audit log, and up to five can be made a day.
              </p>
              {error && <Notice className="mt-4" tone="error">{error}</Notice>}
              <div className="mt-6">
                <Button onClick={download} loading={working} disabled={working} leading={<Download className="h-4 w-4" />}>
                  {working ? 'Preparing…' : 'Download your data'}
                </Button>
              </div>
            </Card>

            <section aria-labelledby="export-contents">
              <SectionHeader title={<span id="export-contents">What the file contains</span>} className="mb-4" />
              <dl className="divide-y divide-border rounded-sm border border-border">
                {INCLUDED.map((item) => (
                  <div key={item.name} className="grid gap-1 px-4 py-3 sm:grid-cols-[12rem_1fr] sm:gap-4">
                    <dt className="text-body font-medium text-ink">{item.name}</dt>
                    <dd className="text-body text-ink-muted">{item.text}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-3 text-caption text-ink-muted">{EXCLUDED}</p>
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
