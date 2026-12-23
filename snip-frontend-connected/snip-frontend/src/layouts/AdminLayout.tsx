import { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  Bell,
  Building2,
  ClipboardList,
  LogOut,
  Mail,
  Menu,
  ShieldCheck,
  Users,
  X,
} from 'lucide-react';
import { SnipLogo } from '../components/SnipLogo';
import { useUnreadCount } from '../components/useUnreadCount';
import { useAuth } from '../context/AuthContext';
import { extractDomain } from '../utils/password';

export function AdminLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const unread = useUnreadCount(location.pathname);
  const [mobileOpen, setMobileOpen] = useState(false);

  const domain = user ? extractDomain(user.email) : '';

  const navItems: { to: string; label: string; icon: typeof Bell; badge?: number }[] = [
    { to: '/admin/users', label: 'Users', icon: Users },
    { to: '/admin/workspace', label: 'Workspace & domain', icon: Building2 },
    { to: '/admin/audit-logs', label: 'Audit log', icon: ClipboardList },
    { to: '/admin/email-log', label: 'Email log', icon: Mail },
    { to: '/admin/system-health', label: 'System health', icon: Activity },
    { to: '/admin/notifications', label: 'Notifications', icon: Bell, badge: unread },
  ];

  function handleSignOut() {
    logout();
    navigate('/admin/login', { replace: true });
  }

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between bg-slate-900 px-4 py-6 text-slate-200">
      <div>
        <div className="px-2">
          <SnipLogo dark badge="ADMIN" />
          {domain && (
            <div className="mt-2 text-xs text-slate-400">
              Company domain · @{domain}
            </div>
          )}
        </div>

        <nav className="mt-8 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) =>
                  `flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                    isActive
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="flex-1">{item.label}</span>
                {item.badge ? (
                  <span
                    aria-label={`${item.badge} unread`}
                    className="rounded-full bg-indigo-500 px-1.5 py-0.5 text-[10px] font-bold leading-none text-white"
                  >
                    {item.badge > 99 ? '99+' : item.badge}
                  </span>
                ) : null}
              </NavLink>
            );
          })}
        </nav>

        <div className="mt-8 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5 text-xs text-slate-400">
          <div className="flex items-center gap-1.5 font-medium text-slate-200">
            <ShieldCheck className="h-4 w-4 text-indigo-400" />
            Admin console
          </div>
          <p className="mt-1 leading-relaxed">
            Sessions expire after 30 minutes of inactivity. All changes are logged.
          </p>
        </div>
      </div>

      <div className="border-t border-slate-800 pt-4">
        <div className="px-2">
          <div className="truncate text-sm font-medium text-white">
            {user?.full_name}
          </div>
          <div className="truncate text-xs text-slate-400">{user?.email}</div>
        </div>
        <button
          type="button"
          onClick={handleSignOut}
          className="mt-3 flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-slate-300 transition hover:bg-slate-800 hover:text-white"
        >
          <LogOut className="h-4 w-4" />
          Sign out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-50">
      {/* Desktop sidebar */}
      <aside className="hidden w-64 shrink-0 lg:block">{sidebarContent}</aside>

      {/* Mobile header & drawer */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-slate-200 bg-slate-900 px-4 py-3 text-white lg:hidden">
          <SnipLogo dark badge="ADMIN" />
          <button
            type="button"
            onClick={() => setMobileOpen((v) => !v)}
            className="rounded-lg p-1.5 text-slate-300 hover:bg-slate-800"
            aria-label="Toggle navigation"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </header>

        {mobileOpen && (
          <div className="fixed inset-0 z-40 flex lg:hidden">
            <div className="w-64 shrink-0">{sidebarContent}</div>
            <div
              className="flex-1 bg-slate-950/50"
              onClick={() => setMobileOpen(false)}
            />
          </div>
        )}

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
