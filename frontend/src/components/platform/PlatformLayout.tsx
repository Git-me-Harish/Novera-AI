import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Building2, LayoutGrid, LifeBuoy, Menu as MenuIcon, ScrollText, ShieldCheck } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { AccountMenu, AppFrame, NavGroup, NavItem, SidebarHeader, type NavEntry, type SidebarProps } from '../Layout';
import { Wordmark } from '../brand/Wordmark';
import { IconButton, MonoLabel } from '../../ui';

const icon = 'h-[18px] w-[18px]';

/** Each entry needs the platform permission its page reads with. */
const NAV: (NavEntry & { permission: string })[] = [
  { to: '/platform', label: 'Overview', icon: <LayoutGrid className={icon} />, end: true, permission: 'platform.tenants.read' },
  { to: '/platform/organizations', label: 'Organizations', icon: <Building2 className={icon} />, permission: 'platform.tenants.read' },
  { to: '/platform/support', label: 'Support access', icon: <LifeBuoy className={icon} />, permission: 'platform.support.request' },
  { to: '/platform/staff', label: 'Staff & roles', icon: <ShieldCheck className={icon} />, permission: 'platform.roles.manage' },
  { to: '/platform/audit', label: 'Audit log', icon: <ScrollText className={icon} />, permission: 'platform.audit.read' },
];

export const PLATFORM_PROFILE = '/platform/profile';

/** Where a platform account lands: the first console page its roles allow. */
export function platformHome(can: (permission: string) => boolean): string {
  return NAV.find((entry) => can(entry.permission))?.to ?? PLATFORM_PROFILE;
}

function PlatformSidebar({ collapsed, onToggleCollapsed, onClose }: SidebarProps) {
  const { can } = useAuth();
  const entries = NAV.filter((entry) => can(entry.permission));
  return (
    <>
      <SidebarHeader collapsed={collapsed} onToggleCollapsed={onToggleCollapsed} onClose={onClose}
        home="/platform" caption="Platform console" />
      <nav className="min-h-0 flex-1 overflow-y-auto px-3 pb-4" aria-label="Sections">
        <NavGroup label="Platform" collapsed={collapsed}>
          {entries.map((entry) => <NavItem key={entry.to} entry={entry} collapsed={collapsed} />)}
        </NavGroup>
      </nav>
      <div className="shrink-0 border-t border-border p-3">
        <AccountMenu collapsed={collapsed} profilePath={PLATFORM_PROFILE} />
      </div>
    </>
  );
}

function PlatformTopBar({ onOpenMenu }: { onOpenMenu: () => void }) {
  return (
    <header className="flex h-14 shrink-0 items-center gap-1 border-b border-border bg-canvas px-2 lg:hidden">
      <IconButton label="Open navigation" onClick={onOpenMenu}>
        <MenuIcon className="h-5 w-5" />
      </IconButton>
      <Link to="/platform" className="ml-1 flex min-w-0 flex-1 items-center gap-2 hover:no-underline">
        <Wordmark size="sm" />
        <MonoLabel as="span">Platform</MonoLabel>
      </Link>
    </header>
  );
}

/**
 * The platform console's shell: separate from the organization workspace,
 * with only the pages the signed-in staff member's roles allow.
 */
export default function PlatformLayout({ children }: { children: ReactNode }) {
  return (
    <AppFrame
      sidebar={(props) => <PlatformSidebar {...props} />}
      topBar={(openMenu) => <PlatformTopBar onOpenMenu={openMenu} />}
    >
      {children}
    </AppFrame>
  );
}
