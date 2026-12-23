import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { ToastProvider } from './components/Toast';
import { AuthProvider, useAuth } from './context/AuthContext';
import { AdminLayout } from './layouts/AdminLayout';
import { WorkspaceLayout } from './layouts/WorkspaceLayout';
import { NotificationsPage } from './pages/NotificationsPage';
import { AdminSystemHealthPage } from './pages/admin/AdminSystemHealthPage';
import { ReportsPage } from './pages/ReportsPage';
import { AdminEmailLogPage } from './pages/admin/AdminEmailLogPage';
import { AdminAuditLogPage } from './pages/admin/AdminAuditLogPage';
import { AdminUsersPage } from './pages/admin/AdminUsersPage';
import { AdminWorkspaceDomainPage } from './pages/admin/AdminWorkspaceDomainPage';
import { InviteUserPage } from './pages/admin/InviteUserPage';
import { AcceptInvitationPage } from './pages/auth/AcceptInvitationPage';
import { AdminSignupPage } from './pages/auth/AdminSignupPage';
import { ForgotPasswordPage } from './pages/auth/ForgotPasswordPage';
import { LoginPage } from './pages/auth/LoginPage';
import { ResetPasswordPage } from './pages/auth/ResetPasswordPage';
import { LinkDetailPage } from './pages/workspace/LinkDetailPage';
import { LinksPage } from './pages/workspace/LinksPage';
import { MemberHomePage } from './pages/workspace/MemberHomePage';
import { PeoplePage } from './pages/workspace/PeoplePage';
import { SharedWithMePage } from './pages/workspace/SharedWithMePage';
import { WorkspacesPage } from './pages/workspace/WorkspacesPage';
import type { UserRole } from './types/api';
import { GoogleCallbackPage } from './pages/auth/GoogleCallbackPage';
function FullScreenSpinner() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50">
      <Loader2 className="h-8 w-8 animate-spin text-indigo-600" />
    </div>
  );
}

function defaultHomeForRole(role: UserRole): string {
  if (role === 'ADMIN') return '/admin/users';
  if (role === 'MEMBER') return '/home';
  return '/workspaces';
}

function RootRedirect() {
  const { user, loading } = useAuth();
  if (loading) return <FullScreenSpinner />;
  if (!user) return <Navigate to="/login" replace />;
  return <Navigate to={defaultHomeForRole(user.role)} replace />;
}

function RequireAuth({
  allowedRoles,
  children,
}: {
  allowedRoles?: UserRole[];
  children: React.ReactElement;
}) {
  const { user, loading } = useAuth();
  if (loading) return <FullScreenSpinner />;
  if (!user) return <Navigate to="/login" replace />;
  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return <Navigate to={defaultHomeForRole(user.role)} replace />;
  }
  return children;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<RootRedirect />} />

      {/* Public Auth & Onboarding Routes */}
      <Route path="/login" element={<LoginPage />} />
      <Route path="/admin/login" element={<LoginPage isAdminPortal />} />
      <Route
  path="/auth/google/callback"
  element={<GoogleCallbackPage />}
/>
      <Route path="/signup" element={<AdminSignupPage />} />
      <Route path="/admin/signup" element={<AdminSignupPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/reset" element={<ResetPasswordPage />} />
      <Route path="/accept-invitation" element={<AcceptInvitationPage />} />
      <Route path="/invite/accept" element={<AcceptInvitationPage />} />

      {/* Admin Console Routes */}
      <Route
        path="/admin"
        element={
          <RequireAuth allowedRoles={['ADMIN']}>
            <AdminLayout />
          </RequireAuth>
        }
      >
        <Route index element={<Navigate to="/admin/users" replace />} />
        <Route path="users" element={<AdminUsersPage />} />
        <Route path="users/invite" element={<InviteUserPage />} />
        <Route path="workspace" element={<AdminWorkspaceDomainPage />} />
        <Route path="audit-logs" element={<AdminAuditLogPage />} />
        <Route path="email-log" element={<AdminEmailLogPage />} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="system-health" element={<AdminSystemHealthPage />} />
      </Route>

      {/* Coordinator, Member, Viewer Workspace Routes */}
      <Route
        element={
          <RequireAuth allowedRoles={['COORDINATOR', 'MEMBER', 'VIEWER']}>
            <WorkspaceLayout />
          </RequireAuth>
        }
      >
        <Route
          path="/home"
          element={
            <RequireAuth allowedRoles={['MEMBER']}>
              <MemberHomePage />
            </RequireAuth>
          }
        />
        <Route path="/workspaces" element={<WorkspacesPage />} />
        <Route path="/workspaces/:workspaceId/links" element={<LinksPage />} />
        <Route
          path="/workspaces/:workspaceId/people"
          element={
            <RequireAuth allowedRoles={['COORDINATOR']}>
              <PeoplePage />
            </RequireAuth>
          }
        />
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/links" element={<LinksPage />} />
        <Route path="/links/:linkId" element={<LinkDetailPage />} />
        <Route
          path="/people"
          element={
            <RequireAuth allowedRoles={['COORDINATOR']}>
              <PeoplePage />
            </RequireAuth>
          }
        />
        <Route
          path="/shared"
          element={
            <RequireAuth allowedRoles={['VIEWER']}>
              <SharedWithMePage />
            </RequireAuth>
          }
        />
      </Route>

      <Route path="*" element={<RootRedirect />} />
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </ToastProvider>
    </BrowserRouter>
  );
}
