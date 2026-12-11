import { Copy, X } from 'lucide-react';
import type { SentOwnerInvitation } from '../../services/platform';
import { Button, IconButton, Input, Notice } from '../../ui';
import { toast } from '../../utils/toast';

/**
 * The result of inviting an owner. When email is not set up the link is the
 * only way in, and the server shows it this once.
 */
export default function OwnerInviteNotice({ invitation, onDismiss }: { invitation: SentOwnerInvitation; onDismiss: () => void }) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(invitation.invite_url);
      toast.success('Link copied');
    } catch {
      toast.error('Copy failed. Select the link and copy it.');
    }
  };

  if (invitation.email_sent) {
    return (
      <Notice tone="success" title={`Invitation sent to ${invitation.email}`}
        action={<IconButton label="Dismiss" onClick={onDismiss}><X className="h-4 w-4" /></IconButton>}>
        They become the organization&apos;s owner when they accept. The link works once and expires.
      </Notice>
    );
  }
  return (
    <Notice
      tone="info"
      title={`Share this link with ${invitation.email}`}
      action={
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input readOnly value={invitation.invite_url} aria-label="Owner invitation link" onFocus={(e) => e.target.select()} className="font-mono text-caption" />
          <Button variant="outline" leading={<Copy className="h-4 w-4" />} onClick={copy}>Copy</Button>
          <IconButton label="Dismiss" onClick={onDismiss}><X className="h-4 w-4" /></IconButton>
        </div>
      }
    >
      Email is not set up on this server, so nothing was sent. The link is shown only now.
    </Notice>
  );
}
