/*AuthContext — application-wide authentication state and helpers*/

import {
  createContext,
  useContext,
  useState,
  useEffect,
  ReactNode,
  useCallback,
  useRef,
} from 'react';
import api, {
  ACTING_ORGANIZATION_KEY,
  AUTH_EXPIRED_EVENT,
  ORGANIZATION_CHANGED_EVENT,
  ORGANIZATION_UNAVAILABLE_EVENT,
  SUPPORT_ENDED_EVENT,
  clearSession,
  clearSupportSession,
  getActingOrganization,
  markSignedIn,
  refreshAccessToken,
  setAccessToken,
  setActingOrganization,
  setSupportSession,
  type OrganizationSummary,
} from '../services/api';
import platformApi from '../services/platform';
import { toast } from '../utils/toast';

export interface User {
  id: string;
  email: string;
  username: string;
  full_name: string | null;
  avatar_url: string | null;
  /** The role in the organization acted in (staff: 'platform'); null when none can be used. */
  role: string | null;
  is_active: boolean;
  is_verified: boolean;
  preferences: Record<string, unknown>;
  metadata: Record<string, unknown>;
  created_at?: string;
  organization_id?: string | null;
  /** The organization this session acts in. */
  organization?: OrganizationSummary | null;
  /** Every organization the person may act in (for the switcher). */
  organizations?: OrganizationSummary[];
  /** Why the organization the session names cannot be used (membership ended, organization suspended). */
  organization_problem?: { code: string; message: string } | null;
  /** What this account may do (app.core.permissions). The server checks every request anyway. */
  permissions?: string[];
  /** Novera staff only: platform_owner, platform_operator, platform_support, platform_auditor. */
  platform_roles?: string[];
  /** Set while a member of Novera's staff works inside an organization under a support grant. */
  support?: SupportContext | null;
}

export interface SupportContext {
  grant_id: string;
  organization_name: string;
  level: 'view' | 'edit';
  expires_at: string;
  break_glass: boolean;
}

interface AuthContextType {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (
    email: string,
    username: string,
    password: string,
    fullName?: string,
    organizationName?: string
  ) => Promise<void>;
  acceptInvitation: (token: string, username: string, password: string, fullName?: string) => Promise<void>;
  logout: () => Promise<void>;
  updateProfile: (data: Partial<User>) => Promise<void>;
  isAuthenticated: boolean;
  isAdmin: boolean;
  /** A Novera staff account: works in the platform console, never inside an organization. */
  isPlatform: boolean;
  /** Novera staff working inside an organization under a support grant. */
  isSupport: boolean;
  /** Open a support session under ``grantId`` (the app then acts inside that organization). */
  startSupport: (grantId: string) => Promise<void>;
  /**
   * Leave the support session for the console as staff. A full page load, so
   * nothing the session loaded from the organization stays in memory.
   */
  endSupport: () => void;
  /** Does the signed-in account hold this permission? */
  can: (permission: string) => boolean;
  /**
   * Act in another of the person's organizations. A full page load, so
   * nothing loaded from the previous organization stays in memory.
   */
  switchOrganization: (organizationId: string) => Promise<void>;
  /** Accept an invitation sent to the signed-in account's address, then act in that organization. */
  joinInvitation: (token: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

/** Start a session: keep its access token (in memory) and the organization it acts in. */
function startSession(response: { access_token: string; user: User }): User {
  setAccessToken(response.access_token);
  markSignedIn();
  setActingOrganization(response.user.organization?.id ?? null);
  announce({ type: 'signed-in', userId: response.user.id });
  return response.user;
}

/*
 * Tabs share the session cookie but not the access token. Signing in or out
 * in one tab is announced so the others follow instead of acting for an
 * account that is no longer signed in.
 */
type SessionMessage = { type: 'signed-in'; userId: string } | { type: 'signed-out' };

const sessionChannel: BroadcastChannel | null =
  typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('novera-session') : null;

function announce(message: SessionMessage): void {
  sessionChannel?.postMessage(message);
}

// A message to show after a full page load (e.g. why the organization changed).
const NOTICE_KEY = 'novera:notice';

function reloadWith(notice: string | null, path?: string): void {
  if (notice) sessionStorage.setItem(NOTICE_KEY, notice);
  if (path) window.location.assign(path);
  else window.location.reload();
}

// Provider
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  // Auth check on mount

  // A page load starts with no access token: the session cookie, if any,
  // buys one.
  const checkAuth = useCallback(async () => {
    if (!(await refreshAccessToken())) {
      clearSession();
      setUser(null);
      setLoading(false);
      return;
    }

    try {
      const userData = (await api.getCurrentUser()) as User;
      // Sessions from before memberships carry no organization key yet.
      if (userData.organization?.id && !getActingOrganization()) setActingOrganization(userData.organization.id);
      setUser(userData);
    } catch {
      clearSession();
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    const notice = sessionStorage.getItem(NOTICE_KEY);
    if (notice) {
      sessionStorage.removeItem(NOTICE_KEY);
      toast.info(notice);
    }
  }, []);

  // Another tab switched organization (or signed out): the tokens are shared,
  // so this tab now acts there too. Reload rather than show one
  // organization's pages with another's data.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== ACTING_ORGANIZATION_KEY || event.newValue === event.oldValue) return;
      if (event.newValue) reloadWith(null, '/chat');
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  // A refresh moved the session elsewhere: the organization it acted in can no longer be used.
  useEffect(() => {
    const onChanged = () => reloadWith('Your access to that organization has ended. You are now in another of your organizations.', '/chat');
    window.addEventListener(ORGANIZATION_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(ORGANIZATION_CHANGED_EVENT, onChanged);
  }, []);

  // Another tab signed out, or signed in (perhaps as someone else): follow it.
  const userRef = useRef<User | null>(null);
  userRef.current = user;
  useEffect(() => {
    if (!sessionChannel) return;
    const onMessage = (event: MessageEvent<SessionMessage>) => {
      const message = event.data;
      if (message?.type === 'signed-out') {
        clearSession();
        setUser(null);
      } else if (message?.type === 'signed-in') {
        if (!userRef.current) void checkAuth();
        else if (userRef.current.id !== message.userId) window.location.reload();
      }
    };
    sessionChannel.addEventListener('message', onMessage);
    return () => sessionChannel.removeEventListener('message', onMessage);
  }, [checkAuth]);

  // The API client refreshes on 401 (single-flight) and emits this event when
  // the session cannot be renewed; an interceptor on the global axios
  // instance never saw requests made through the API client.
  useEffect(() => {
    const onExpired = () => setUser(null);
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  // Support sessions: the server ended it (revoked, expired, suspended, role
  // removed). The staff account is still signed in; go back to it.
  const reloadUser = useCallback(async () => {
    try {
      setUser((await api.getCurrentUser()) as User);
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    const onEnded = (event: Event) => {
      toast.error((event as CustomEvent<string | undefined>).detail || 'Support access has ended.');
      void reloadUser();
    };
    window.addEventListener(SUPPORT_ENDED_EVENT, onEnded);
    return () => window.removeEventListener(SUPPORT_ENDED_EVENT, onEnded);
  }, [reloadUser]);

  // The organization this session acts in can no longer be used (membership
  // ended, organization suspended). The account reloads with the reason and
  // the organizations still open, and the workspace shows them.
  useEffect(() => {
    const onUnavailable = () => void reloadUser();
    window.addEventListener(ORGANIZATION_UNAVAILABLE_EVENT, onUnavailable);
    return () => window.removeEventListener(ORGANIZATION_UNAVAILABLE_EVENT, onUnavailable);
  }, [reloadUser]);

  const startSupport = useCallback(async (grantId: string) => {
    const session = await platformApi.startSupportSession(grantId);
    setSupportSession({
      token: session.access_token,
      expires_at: session.expires_at,
      grant_id: grantId,
      organization_name: session.grant.organization_name,
    });
    try {
      setUser((await api.getCurrentUser()) as User);
    } catch (error) {
      clearSupportSession();
      throw error;
    }
  }, []);

  const endSupport = useCallback(() => {
    clearSupportSession();
    window.location.assign('/platform/support');
  }, []);

  // Auth actions
  const login = useCallback(async (email: string, password: string) => {
    const response = await api.login(email, password);
    setUser(startSession(response));
  }, []);

  const register = useCallback(
    async (
      email: string,
      username: string,
      password: string,
      fullName?: string,
      organizationName?: string
    ) => {
      const response = await api.register(email, username, password, fullName, organizationName);
      setUser(startSession(response));
    },
    []
  );

  const acceptInvitation = useCallback(
    async (token: string, username: string, password: string, fullName?: string) => {
      const response = await api.acceptInvitation({ token, username, password, full_name: fullName });
      setUser(startSession(response));
    },
    []
  );

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // Signed out here regardless; the session expires on its own.
    }
    clearSession();
    announce({ type: 'signed-out' });
    setUser(null);
  }, []);

  const switchOrganization = useCallback(async (organizationId: string) => {
    const response = await api.switchOrganization(organizationId);
    // The page reloads: its next refresh asks for this organization.
    setActingOrganization(response.user.organization?.id ?? organizationId);
    window.location.assign('/chat');
  }, []);

  const joinInvitation = useCallback(async (token: string) => {
    const response = await api.acceptInvitationSignedIn(token);
    setActingOrganization(response.user.organization?.id ?? null);
    const name = response.user.organization?.display_name || response.user.organization?.name;
    reloadWith(name ? `You joined ${name}.` : null, '/chat');
  }, []);

  const updateProfile = useCallback(async (data: Partial<User>) => {
    const updatedUser = await api.updateProfile({
      full_name: data.full_name ?? undefined,
      avatar_url: data.avatar_url ?? undefined,
      preferences: data.preferences,
      metadata: data.metadata,
    });
    setUser(updatedUser as User);
  }, []);

  const value: AuthContextType = {
    user,
    loading,
    login,
    register,
    acceptInvitation,
    logout,
    updateProfile,
    isAuthenticated: !!user,
    // Organization administrators, and Novera staff in a support session (whose
    // pages then follow the grant's permissions). Platform accounts on their
    // own hold no access inside an organization.
    isAdmin: user?.role === 'admin' || user?.role === 'org_admin' || user?.role === 'support',
    isPlatform: user?.role === 'platform',
    isSupport: user?.role === 'support',
    startSupport,
    endSupport,
    can: (permission: string) => Boolean(user?.permissions?.includes(permission)),
    switchOrganization,
    joinInvitation,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextType {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}