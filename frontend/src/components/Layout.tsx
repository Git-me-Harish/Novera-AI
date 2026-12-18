import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import { Activity, Bot, Building2, ChevronsLeft, ChevronsRight, ClipboardCheck, Download, FileText, History, LayoutGrid, Library, LifeBuoy, LogOut, Menu as MenuIcon, MessageSquare, Monitor, Moon, Palette, Pin, Plus, ScrollText, Search, Sun, User, Users, X } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { useAppearance, type ModePreference } from '../contexts/AppearanceContext';
import { useConversation } from '../contexts/ConversationContext';
import { errorMessage } from '../services/api';
import { toast } from '../utils/toast';
import { Wordmark } from './brand/Wordmark';
import CommandPalette from './common/CommandPalette';
import SupportBanner from './support/SupportBanner';
import { useCommandPalette } from '../hooks/useCommandPalette';
import { Avatar, IconButton, Menu, MonoLabel, cn, type MenuItem } from '../ui';

export interface NavEntry {
  to: string;
  label: string;
  icon: ReactNode;
  end?: boolean;
  /** Shown only to people holding this permission (the server checks it on every request too). */
  permission?: string;
}

const WORKSPACE_NAV: NavEntry[] = [
  { to: '/chat', label: 'Chat', icon: <MessageSquare className="h-[18px] w-[18px]" />, permission: 'chat.use' },
  { to: '/conversations', label: 'Conversations', icon: <History className="h-[18px] w-[18px]" />, permission: 'conversations.own' },
  { to: '/documents', label: 'Documents', icon: <FileText className="h-[18px] w-[18px]" />, permission: 'documents.read' },
];

const ADMIN_NAV: NavEntry[] = [
  { to: '/admin', label: 'Overview', icon: <LayoutGrid className="h-[18px] w-[18px]" />, end: true, permission: 'usage.read' },
  { to: '/admin/members', label: 'Members', icon: <Users className="h-[18px] w-[18px]" />, permission: 'members.read' },
  { to: '/admin/knowledge', label: 'Knowledge access', icon: <Library className="h-[18px] w-[18px]" />, permission: 'knowledge_bases.manage' },
  { to: '/admin/usage', label: 'Usage & limits', icon: <Activity className="h-[18px] w-[18px]" />, permission: 'usage.read' },
  { to: '/admin/audit', label: 'Audit log', icon: <ScrollText className="h-[18px] w-[18px]" />, permission: 'audit.read' },
  { to: '/admin/ai', label: 'AI models', icon: <Bot className="h-[18px] w-[18px]" />, permission: 'settings.ai.read' },
  { to: '/admin/evaluation', label: 'Answer quality', icon: <ClipboardCheck className="h-[18px] w-[18px]" />, permission: 'evaluation.read' },
  { to: '/admin/customization', label: 'Customization', icon: <Palette className="h-[18px] w-[18px]" />, permission: 'settings.branding.read' },
  { to: '/admin/support', label: 'Support access', icon: <LifeBuoy className="h-[18px] w-[18px]" />, permission: 'support.approve' },
  { to: '/admin/data', label: 'Your data', icon: <Download className="h-[18px] w-[18px]" />, permission: 'organization.export' },
];

const COLLAPSE_KEY = 'novera:sidebar-collapsed';

export interface SidebarProps {
  collapsed: boolean;
  /** Laptop and up: collapse to icons. */
  onToggleCollapsed?: () => void;
  /** Mobile drawer: close it. */
  onClose?: () => void;
}

/**
 * App shell. Laptop and up: a white sidebar on a hairline rule (collapsible
 * to icons). Below that: a slim top bar and a slide-in navigation drawer.
 * The organization workspace and the platform console share it.
 */
export function AppFrame({ sidebar, topBar, children, extra, banner }: {
  sidebar: (props: SidebarProps) => ReactNode;
  topBar: (openMenu: () => void) => ReactNode;
  children: ReactNode;
  /** Rendered once beside the frame (dialogs such as the command palette). */
  extra?: ReactNode;
  /** A strip above the content on every page (support access notices). */
  banner?: ReactNode;
}) {
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === '1';
    } catch {
      return false;
    }
  });

  // Close the mobile drawer whenever the route changes.
  useEffect(() => setDrawerOpen(false), [location.pathname]);

  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && setDrawerOpen(false);
    document.addEventListener('keydown', onKey);
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = previous;
    };
  }, [drawerOpen]);

  const toggleCollapsed = useCallback(() => {
    setCollapsed((value) => {
      try {
        localStorage.setItem(COLLAPSE_KEY, value ? '0' : '1');
      } catch {
        /* not persisted */
      }
      return !value;
    });
  }, []);

  return (
    <div className="flex h-dvh overflow-hidden bg-canvas">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[80] focus:rounded-pill focus:bg-primary focus:px-4 focus:py-2 focus:text-primary-on">
        Skip to content
      </a>

      <aside
        aria-label="Main navigation"
        className={cn(
          'hidden shrink-0 border-r border-border bg-canvas transition-[width] duration-200 ease-out lg:flex lg:flex-col',
          collapsed ? 'w-[76px]' : 'w-[288px]',
        )}
      >
        {sidebar({ collapsed, onToggleCollapsed: toggleCollapsed })}
      </aside>

      {drawerOpen && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className="absolute inset-0 bg-ink/40 animate-fade-in" onClick={() => setDrawerOpen(false)} aria-hidden />
          <aside className="relative flex h-full w-[min(88vw,320px)] flex-col border-r border-border bg-canvas animate-drawer-in">
            {sidebar({ collapsed: false, onClose: () => setDrawerOpen(false) })}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        {banner}
        {topBar(() => setDrawerOpen(true))}
        <main id="main" tabIndex={0} aria-label="Content" className="min-h-0 flex-1 overflow-y-auto focus:outline-none">
          {children}
        </main>
      </div>

      {extra}
    </div>
  );
}

/** The organization workspace: chat, conversations and, for administrators, administration. */
export default function Layout({ children }: { children: ReactNode }) {
  const palette = useCommandPalette();
  // Search and the command palette cover conversations: people of the organization only.
  const hasChat = useAuth().can('chat.use');
  return (
    <AppFrame
      sidebar={({ collapsed, onToggleCollapsed, onClose }) => (
        <Sidebar
          collapsed={collapsed}
          onToggleCollapsed={onToggleCollapsed}
          onClose={onClose}
          onSearch={onClose ? () => { onClose(); palette.open(); } : palette.open}
        />
      )}
      topBar={(openMenu) => <TopBar onOpenMenu={openMenu} onSearch={palette.open} />}
      extra={hasChat && <CommandPalette isOpen={palette.isOpen} onClose={palette.close} />}
      banner={<SupportBanner />}
    >
      {children}
    </AppFrame>
  );
}

function TopBar({ onOpenMenu, onSearch }: { onOpenMenu: () => void; onSearch: () => void }) {
  const navigate = useNavigate();
  const hasChat = useAuth().can('chat.use');
  return (
    <header className="flex h-14 shrink-0 items-center gap-1 border-b border-border bg-canvas px-2 lg:hidden">
      <IconButton label="Open navigation" onClick={onOpenMenu}>
        <MenuIcon className="h-5 w-5" />
      </IconButton>
      <Link to={hasChat ? '/chat' : '/admin'} className="ml-1 flex min-w-0 flex-1 items-center hover:no-underline">
        <Wordmark size="sm" />
      </Link>
      {hasChat && (
        <>
          <IconButton label="Search" onClick={onSearch}>
            <Search className="h-5 w-5" />
          </IconButton>
          <IconButton label="New chat" onClick={() => navigate('/chat')}>
            <Plus className="h-5 w-5" />
          </IconButton>
        </>
      )}
    </header>
  );
}

/** The wordmark (linking home) and the collapse or close control. */
export function SidebarHeader({ collapsed, onToggleCollapsed, onClose, home, caption }: SidebarProps & {
  home: string;
  /** A small label under the wordmark, e.g. which console this is. */
  caption?: string;
}) {
  return (
    <div className={cn('flex h-16 shrink-0 items-center', collapsed ? 'justify-center' : 'justify-between pl-5 pr-3')}>
      {!collapsed && (
        <Link to={home} className="flex min-w-0 flex-col hover:no-underline">
          <Wordmark />
          {caption && <MonoLabel as="span" className="mt-0.5">{caption}</MonoLabel>}
        </Link>
      )}
      {onClose ? (
        <IconButton label="Close navigation" onClick={onClose}><X className="h-5 w-5" /></IconButton>
      ) : (
        <IconButton label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={onToggleCollapsed}>
          {collapsed ? <ChevronsRight className="h-5 w-5" /> : <ChevronsLeft className="h-5 w-5" />}
        </IconButton>
      )}
    </div>
  );
}

function Sidebar({ collapsed, onToggleCollapsed, onClose, onSearch }: SidebarProps & { onSearch: () => void }) {
  const { can } = useAuth();
  const navigate = useNavigate();
  const { recent, currentConversationId } = useConversation();
  const hasChat = can('chat.use');
  const allowed = (entry: NavEntry) => !entry.permission || can(entry.permission);
  const workspace = WORKSPACE_NAV.filter(allowed);
  const administration = ADMIN_NAV.filter(allowed);
  const pinned = recent.filter((c) => c.is_pinned);
  const latest = recent.filter((c) => !c.is_pinned).slice(0, 12);

  return (
    <>
      <SidebarHeader collapsed={collapsed} onToggleCollapsed={onToggleCollapsed} onClose={onClose} home={hasChat ? '/chat' : '/admin'} />

      {hasChat && <div className={cn('flex shrink-0 flex-col gap-2', collapsed ? 'items-center px-3 pb-3' : 'px-4 pb-4')}>
        {collapsed ? (
          <>
            <IconButton label="New chat" tone="primary" onClick={() => navigate('/chat')}><Plus className="h-5 w-5" /></IconButton>
            <IconButton label="Search (Ctrl K)" onClick={onSearch}><Search className="h-5 w-5" /></IconButton>
          </>
        ) : (
          <>
            <button
              type="button"
              onClick={() => navigate('/chat')}
              className="flex h-11 w-full items-center justify-center gap-2 rounded-pill bg-primary text-button font-medium text-primary-on transition-colors hover:bg-primary/90"
            >
              <Plus className="h-4 w-4" aria-hidden /> New chat
            </button>
            <button
              type="button"
              onClick={onSearch}
              className="flex h-10 w-full items-center gap-2.5 rounded-xs border border-border px-3 text-caption text-ink-muted transition-colors hover:border-control hover:text-ink"
            >
              <Search className="h-4 w-4" aria-hidden />
              <span className="flex-1 text-left">Search</span>
              <kbd className="rounded-xs border border-border px-1.5 font-mono text-micro">Ctrl K</kbd>
            </button>
          </>
        )}
      </div>}

      <nav className={cn('min-h-0 flex-1 overflow-y-auto pb-4', collapsed ? 'px-3' : 'px-3')} aria-label="Sections">
        {workspace.length > 0 && (
          <NavGroup label="Workspace" collapsed={collapsed}>
            {workspace.map((entry) => <NavItem key={entry.to} entry={entry} collapsed={collapsed} />)}
          </NavGroup>
        )}

        {!collapsed && pinned.length > 0 && (
          <NavGroup label="Pinned" collapsed={false}>
            {pinned.map((c) => (
              <ConversationLink key={c.id} id={c.id} title={c.title} active={c.id === currentConversationId} pinned />
            ))}
          </NavGroup>
        )}
        {!collapsed && latest.length > 0 && (
          <NavGroup label="Recent" collapsed={false}>
            {latest.map((c) => (
              <ConversationLink key={c.id} id={c.id} title={c.title} active={c.id === currentConversationId} />
            ))}
          </NavGroup>
        )}

        {administration.length > 0 && (
          <NavGroup label="Administration" collapsed={collapsed}>
            {administration.map((entry) => <NavItem key={entry.to} entry={entry} collapsed={collapsed} />)}
          </NavGroup>
        )}
      </nav>

      <div className={cn('shrink-0 border-t border-border', collapsed ? 'p-3' : 'p-3')}>
        <AccountMenu collapsed={collapsed} />
      </div>
    </>
  );
}

export function NavGroup({ label, collapsed, children }: { label: string; collapsed: boolean; children: ReactNode }) {
  return (
    <div className="mt-5 first:mt-1">
      {collapsed ? <div className="mx-auto mb-2 h-px w-6 bg-border" aria-hidden /> : <MonoLabel className="mb-1.5 px-2">{label}</MonoLabel>}
      <ul className="flex flex-col gap-0.5">{children}</ul>
    </div>
  );
}

export function NavItem({ entry, collapsed }: { entry: NavEntry; collapsed: boolean }) {
  return (
    <li>
      <NavLink
        to={entry.to}
        end={entry.end}
        title={collapsed ? entry.label : undefined}
        aria-label={collapsed ? entry.label : undefined}
        className={({ isActive }) =>
          cn(
            'flex min-h-10 items-center gap-3 rounded-sm text-caption text-ink transition-colors hover:bg-surface hover:no-underline',
            collapsed ? 'justify-center px-0' : 'px-2.5',
            isActive && 'bg-surface font-medium',
          )
        }
      >
        <span className="inline-flex shrink-0" aria-hidden>{entry.icon}</span>
        {!collapsed && <span className="truncate">{entry.label}</span>}
      </NavLink>
    </li>
  );
}

function ConversationLink({ id, title, active, pinned }: { id: string; title: string; active: boolean; pinned?: boolean }) {
  return (
    <li>
      <Link
        to={`/chat/${id}`}
        aria-current={active ? 'page' : undefined}
        className={cn(
          'flex min-h-9 items-center gap-2 rounded-sm px-2.5 text-caption text-ink transition-colors hover:bg-surface hover:no-underline',
          active ? 'bg-surface font-medium' : 'text-ink/85',
        )}
      >
        {pinned && <Pin className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden />}
        <span className="truncate">{title}</span>
      </Link>
    </li>
  );
}

const MODES: { id: ModePreference; label: string; icon: ReactNode }[] = [
  { id: 'light', label: 'Light', icon: <Sun className="h-4 w-4" /> },
  { id: 'dark', label: 'Dark', icon: <Moon className="h-4 w-4" /> },
  { id: 'system', label: 'Match system', icon: <Monitor className="h-4 w-4" /> },
];

export function AccountMenu({ collapsed, profilePath = '/profile' }: { collapsed: boolean; profilePath?: string }) {
  const { user, logout, isSupport, switchOrganization } = useAuth();
  const { darkAvailable, preference, setPreference } = useAppearance();
  const navigate = useNavigate();
  if (!user) return null;
  const name = user.full_name || user.username;
  // The switcher appears once someone belongs to more than one organization.
  const organizations = isSupport ? [] : user.organizations ?? [];
  const current = user.organization;
  const switchTo = (id: string) => {
    switchOrganization(id).catch((err) => toast.error(errorMessage(err, 'Could not switch organization')));
  };

  const items: MenuItem[] = [
    ...(organizations.length > 1
      ? organizations.map((org) => ({
          label: org.display_name || org.name,
          icon: <Building2 className="h-4 w-4" />,
          checked: org.id === current?.id,
          onSelect: () => { if (org.id !== current?.id) switchTo(org.id); },
        }))
      : []),
    // A support session changes nothing on the staff account; its profile waits in the console.
    ...(isSupport ? [] : [{ label: 'Profile & security', icon: <User className="h-4 w-4" />, onSelect: () => navigate(profilePath), separated: organizations.length > 1 }]),
    ...(darkAvailable
      ? MODES.map((m, i) => ({ label: m.label, icon: m.icon, checked: preference === m.id, onSelect: () => setPreference(m.id), separated: i === 0 }))
      : []),
    { label: 'Sign out', icon: <LogOut className="h-4 w-4" />, onSelect: () => { void logout(); navigate('/login'); }, separated: true },
  ];

  return (
    <Menu
      label="Account"
      align="start"
      items={items}
      trigger={(props) => (
        <button
          {...props}
          type="button"
          className={cn(
            'flex w-full items-center gap-3 rounded-sm text-left transition-colors hover:bg-surface',
            collapsed ? 'justify-center p-1' : 'p-2',
          )}
          aria-label={`Account: ${name}`}
        >
          <Avatar name={name} size="sm" />
          {!collapsed && (
            <span className="min-w-0 flex-1">
              <span className="block truncate text-caption font-medium text-ink">{name}</span>
              <span className="block truncate text-micro text-ink-muted">
                {organizations.length > 1 && current ? current.display_name || current.name : user.email}
              </span>
            </span>
          )}
        </button>
      )}
    />
  );
}
