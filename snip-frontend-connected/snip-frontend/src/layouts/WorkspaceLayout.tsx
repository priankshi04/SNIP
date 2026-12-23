import { useEffect, useState } from 'react';
import {
  NavLink,
  Outlet,
  useLocation,
  useNavigate,
  useParams,
} from 'react-router-dom';
import {
  Bell,
  CheckCircle2,
  FileText,
  FolderKanban,
  Home,
  Link2,
  LogOut,
  Menu,
  Share2,
  Users,
  X,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import { RoleBadge } from '../components/Badges';
import { SnipLogo } from '../components/SnipLogo';
import { useUnreadCount } from '../components/useUnreadCount';
import { useAuth } from '../context/AuthContext';
import type { Workspace } from '../types/api';
import { formatCompanyNameFromDomain } from '../utils/format';
import { extractDomain } from '../utils/password';

export function WorkspaceLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const { workspaceId } = useParams();

  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selectedWsId, setSelectedWsId] = useState<string>(
    () => workspaceId || localStorage.getItem('snip_active_ws') || ''
  );
  const [mobileOpen, setMobileOpen] = useState(false);
  const unread = useUnreadCount(location.pathname);
  const [showJoinedBanner, setShowJoinedBanner] = useState(
    Boolean((location.state as { justJoined?: boolean } | null)?.justJoined)
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const list = await apiRequest<Workspace[]>('/workspaces');
        if (cancelled) return;
        setWorkspaces(list);
        if (workspaceId) {
          setSelectedWsId(workspaceId);
          localStorage.setItem('snip_active_ws', workspaceId);
        } else if (list.length > 0 && !list.some((w) => w.id === selectedWsId)) {
          setSelectedWsId(list[0].id);
          localStorage.setItem('snip_active_ws', list[0].id);
        } else if (list.length === 0) {
          // e.g. a Viewer with only single-link shares: no workspace to point at.
          setSelectedWsId('');
          localStorage.removeItem('snip_active_ws');
        }
      } catch {
        // Ignore; individual pages surface errors cleanly
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [workspaceId]);

  const domain = user ? extractDomain(user.email) : '';
  const companyName = domain ? formatCompanyNameFromDomain(domain) : 'Snip';

  const roleItems = (() => {
    if (user?.role === 'COORDINATOR') {
      return [
        { to: '/workspaces', label: 'Workspaces', icon: FolderKanban },
        {
          to: selectedWsId ? `/workspaces/${selectedWsId}/links` : '/links',
          label: 'Links',
          icon: Link2,
        },
        {
          to: selectedWsId ? `/workspaces/${selectedWsId}/people` : '/people',
          label: 'People',
          icon: Users,
        },
      ];
    }
    if (user?.role === 'MEMBER') {
      return [
        { to: '/home', label: 'Home', icon: Home },
        { to: '/workspaces', label: 'Workspaces', icon: FolderKanban },
        {
          to: selectedWsId ? `/workspaces/${selectedWsId}/links` : '/links',
          label: 'Links',
          icon: Link2,
        },
      ];
    }
    return [
      { to: '/workspaces', label: 'Workspaces', icon: FolderKanban },
      {
        to: selectedWsId ? `/workspaces/${selectedWsId}/links` : '/links',
        label: 'Links',
        icon: Link2,
      },
      { to: '/shared', label: 'Shared with me', icon: Share2 },
    ];
  })();

  const navItems: { to: string; label: string; icon: typeof Bell; badge?: number }[] = [
    ...roleItems,
    { to: '/reports', label: 'Reports', icon: FileText },
    { to: '/notifications', label: 'Notifications', icon: Bell, badge: unread },
  ];

  function handleWorkspaceSwitch(newId: string) {
    setSelectedWsId(newId);
    localStorage.setItem('snip_active_ws', newId);
    if (location.pathname.includes('/people')) {
      navigate(`/workspaces/${newId}/people`);
    } else if (location.pathname.includes('/links')) {
      navigate(`/workspaces/${newId}/links`);
    }
  }

  function handleSignOut() {
    logout();
    navigate('/login', { replace: true });
  }

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between border-r border-slate-200 bg-white px-4 py-6">
      <div>
        <div className="px-2">
          <SnipLogo />
          {domain && (
            <div className="mt-1.5 text-xs text-slate-500">
              {companyName} · @{domain}
            </div>
          )}
        </div>

        {/* Workspace dropdown switcher matching PDF Module 2 */}
        {workspaces.length > 0 && (
          <div className="mt-6 px-1">
            <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Workspace
            </label>
            <select
              value={selectedWsId}
              onChange={(e) => handleWorkspaceSwitch(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-800 focus:border-indigo-600 focus:bg-white focus:outline-none"
            >
              {workspaces.map((ws) => (
                <option key={ws.id} value={ws.id}>
                  {ws.name}
                </option>
              ))}
            </select>
          </div>
        )}

        <nav className="mt-6 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.label}
                to={item.to}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) =>
                  `flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                    isActive
                      ? 'bg-indigo-50 text-indigo-700'
                      : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="flex-1">{item.label}</span>
                {item.badge ? (
                  <span
                    aria-label={`${item.badge} unread`}
                    className="rounded-full bg-indigo-600 px-1.5 py-0.5 text-[10px] font-bold leading-none text-white"
                  >
                    {item.badge > 99 ? '99+' : item.badge}
                  </span>
                ) : null}
              </NavLink>
            );
          })}
        </nav>
      </div>

      <div className="border-t border-slate-200 pt-4">
        <div className="flex items-center justify-between gap-2 px-2">
          <div className="min-w-0">
            <div className="truncate text-sm font-medium text-slate-900">
              {user?.full_name}
            </div>
            <div className="truncate text-xs text-slate-500">{user?.email}</div>
          </div>
          {user && <RoleBadge role={user.role} />}
        </div>
        <button
          type="button"
          onClick={handleSignOut}
          className="mt-3 flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
        >
          <LogOut className="h-4 w-4" />
          Sign out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside className="hidden w-64 shrink-0 lg:block">{sidebarContent}</aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:hidden">
          <SnipLogo />
          <button
            type="button"
            onClick={() => setMobileOpen((v) => !v)}
            className="rounded-lg p-1.5 text-slate-600 hover:bg-slate-100"
            aria-label="Toggle navigation"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </header>

        {mobileOpen && (
          <div className="fixed inset-0 z-40 flex lg:hidden">
            <div className="w-64 shrink-0">{sidebarContent}</div>
            <div
              className="flex-1 bg-slate-950/40"
              onClick={() => setMobileOpen(false)}
            />
          </div>
        )}

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-8">
          {showJoinedBanner && (
            <div className="mb-6 flex items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
              <div className="flex items-center gap-2.5">
                <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
                <span>
                  You’ve joined Snip. Your invite link has been used up, so it can’t be opened again.
                </span>
              </div>
              <button
                type="button"
                onClick={() => setShowJoinedBanner(false)}
                className="rounded p-1 text-emerald-700 hover:bg-emerald-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          )}

          <Outlet context={{ workspaces, selectedWsId, setWorkspaces }} />
        </main>
      </div>
    </div>
  );
}
