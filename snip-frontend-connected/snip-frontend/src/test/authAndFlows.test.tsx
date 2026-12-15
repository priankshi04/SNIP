import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/Toast';
import { AuthProvider } from '../context/AuthContext';
import { AdminUsersPage } from '../pages/admin/AdminUsersPage';
import { AcceptInvitationPage } from '../pages/auth/AcceptInvitationPage';
import { AdminSignupPage } from '../pages/auth/AdminSignupPage';
import { LoginPage } from '../pages/auth/LoginPage';
import { LinksPage } from '../pages/workspace/LinksPage';
import { evaluatePassword, extractDomain, isPublicEmailDomain } from '../utils/password';

function mockJsonResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: {
      get: (name: string) =>
        name.toLowerCase() === 'content-type' ? 'application/json' : null,
    },
    text: async () => JSON.stringify(body),
    json: async () => body,
  } as unknown as Response;
}

function renderWithProviders(ui: React.ReactElement, initialEntries = ['/']) {
  return render(
    <MemoryRouter initialEntries={initialEntries}>
      <ToastProvider>
        <AuthProvider>{ui}</AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

describe('Password & Domain Utilities', () => {
  it('enforces 12+ chars, upper, lower, digit, symbol', () => {
    expect(evaluatePassword('short1!').isValid).toBe(false);
    expect(evaluatePassword('Alllowercase12!').isValid).toBe(true);
    expect(evaluatePassword('alllowercase12!').hasUpperAndLower).toBe(false);
    expect(evaluatePassword('ValidPass123!').isValid).toBe(true);
  });

  it('rejects personal email providers for company signup', () => {
    expect(extractDomain('Priya@Acme.in')).toBe('acme.in');
    expect(isPublicEmailDomain('gmail.com')).toBe(true);
    expect(isPublicEmailDomain('acme.in')).toBe(false);
  });
});

describe('Admin Signup & Email Verification Flow', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('flags personal email domain inline before submission', () => {
    renderWithProviders(<AdminSignupPage />);
    fireEvent.change(screen.getByPlaceholderText('priya@acme.in'), {
      target: { value: 'priya@gmail.com' },
    });
    expect(
      screen.getByText(/Personal email providers \(Gmail, Yahoo, Outlook\)/i)
    ).toBeInTheDocument();
  });
});

describe('Invitation Accept Flow', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows expired card when backend returns 410', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValueOnce(
        mockJsonResponse({ detail: 'This invitation has expired.' }, 410)
      )
    );

    renderWithProviders(
      <AcceptInvitationPage />,
      ['/accept-invitation?token=abcdefghijklmnopqrstuvwxyz123456']
    );

    await waitFor(() => {
      expect(screen.getByText('This invite has expired')).toBeInTheDocument();
    });
  });

  it('shows cancelled card when backend returns 409 revoked', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValueOnce(
        mockJsonResponse({ detail: 'This invitation has been revoked.' }, 409)
      )
    );

    renderWithProviders(
      <AcceptInvitationPage />,
      ['/accept-invitation?token=abcdefghijklmnopqrstuvwxyz123456']
    );

    await waitFor(() => {
      expect(screen.getByText('This invite was cancelled')).toBeInTheDocument();
    });
  });

  it('verifies token and renders Set password form', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValueOnce(
        mockJsonResponse({
          message: 'Invitation email verified successfully.',
          email_verified: true,
          password_setup_required: true,
        })
      )
    );

    renderWithProviders(
      <AcceptInvitationPage />,
      ['/accept-invitation?token=abcdefghijklmnopqrstuvwxyz123456']
    );

    await waitFor(() => {
      expect(screen.getByText('Set your password')).toBeInTheDocument();
    });
    expect(screen.getByText('Set password & join Snip')).toBeInTheDocument();
  });
});

describe('Login Flow', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows Account disabled card on 403 disabled response', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValueOnce(
        mockJsonResponse({ detail: 'This account is disabled.' }, 403)
      )
    );

    renderWithProviders(<LoginPage isAdminPortal={false} />);

    fireEvent.click(screen.getByRole('button', { name: /Password/i }));
    fireEvent.change(screen.getByPlaceholderText('you@acme.in'), {
      target: { value: 'meena@acme.in' },
    });
    fireEvent.change(screen.getByPlaceholderText('Enter your password'), {
      target: { value: 'StrongPassword123!' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Sign in with password/i }));

    await waitFor(() => {
      expect(screen.getByText('Your account is disabled')).toBeInTheDocument();
    });
  });
});

describe('Admin Users & Workspace Links Flows', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders admin users list and opens Disable confirmation modal', async () => {
    localStorage.setItem('snip_access_token', 'fake-admin-token');

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/me')) {
          return Promise.resolve(
            mockJsonResponse({
              user_id: 'admin-1',
              full_name: 'Priya Menon',
              email: 'priya@acme.in',
              tenant_id: 't-1',
              role: 'ADMIN',
              status: 'ACTIVE',
              is_email_verified: true,
            })
          );
        }
        return Promise.resolve(
          mockJsonResponse({
            total: 2,
            limit: 20,
            offset: 0,
            users: [
              {
                id: 'admin-1',
                full_name: 'Priya Menon',
                email: 'priya@acme.in',
                role: 'ADMIN',
                status: 'ACTIVE',
                is_email_verified: true,
                last_login_at: '2026-12-15T10:00:00Z',
                created_at: '2026-12-01T10:00:00Z',
              },
              {
                id: 'member-1',
                full_name: 'Meena S',
                email: 'meena@acme.in',
                role: 'MEMBER',
                status: 'ACTIVE',
                is_email_verified: true,
                last_login_at: null,
                created_at: '2026-12-05T10:00:00Z',
              },
            ],
          })
        );
      })
    );

    renderWithProviders(<AdminUsersPage />);

    await waitFor(() => {
      expect(screen.getByText('Meena S')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Disable' }));
    expect(screen.getByText('Disable Meena S?')).toBeInTheDocument();
  });

  it('validates Coordinator max 3-char custom alias before submitting', async () => {
    localStorage.setItem('snip_access_token', 'fake-token');
    localStorage.setItem('snip_active_ws', 'ws-1');

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/me')) {
          return Promise.resolve(
            mockJsonResponse({
              user_id: 'u-1',
              full_name: 'Arun Kumar',
              email: 'arun@acme.in',
              tenant_id: 't-1',
              role: 'COORDINATOR',
              status: 'ACTIVE',
              is_email_verified: true,
            })
          );
        }
        return Promise.resolve(mockJsonResponse([]));
      })
    );

    renderWithProviders(<LinksPage />);

    await waitFor(() => {
      expect(
        screen.getByPlaceholderText('https://example.com/landing-page')
      ).toBeInTheDocument();
    });

    fireEvent.change(screen.getByPlaceholderText('https://example.com/landing-page'), {
      target: { value: 'https://acme.in/sale' },
    });
    fireEvent.change(screen.getByPlaceholderText('e.g. hi (1–3 chars)'), {
      target: { value: 'toolong' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Create link/i }));

    await waitFor(() => {
      expect(
        screen.getByText('Coordinator custom aliases cannot exceed 3 characters.')
      ).toBeInTheDocument();
    });
  });
});
