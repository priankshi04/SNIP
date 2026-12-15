export type UserRole = 'ADMIN' | 'COORDINATOR' | 'MEMBER' | 'VIEWER';
export type UserStatus = 'PENDING' | 'ACTIVE' | 'DISABLED';
export type WorkspaceRole = 'MEMBER' | 'VIEWER';
export type InviteExpiryHours = 24 | 48 | 168;

export interface CurrentUser {
  user_id: string;
  full_name: string;
  email: string;
  tenant_id: string;
  role: UserRole;
  status: UserStatus;
  is_email_verified: boolean;
}

export interface SessionTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface PasswordSetupLoginResponse {
  message: string;
  requires_password_setup: true;
  access_token: string;
  token_type: string;
}

export type LoginResponse = SessionTokenResponse | PasswordSetupLoginResponse;

export interface SignupResponse {
  message: string;
  tenant_id: string;
  workspace_id: string;
  user_id: string;
  email: string;
  otp_expires_in_minutes: number;
}

export interface AdminUser {
  id: string;
  full_name: string;
  email: string;
  role: UserRole;
  status: UserStatus;
  is_email_verified: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface AdminUserListResponse {
  total: number;
  limit: number;
  offset: number;
  users: AdminUser[];
}

export interface AdminUserActionResponse {
  message: string;
  user_id: string;
  status: UserStatus;
}

export interface RoleUpdateResponse {
  message: string;
  user_id: string;
  previous_role: UserRole;
  new_role: UserRole;
}

export interface InvitationCreateResponse {
  message: string;
  user_id: string;
  invitation_id: string;
  email: string;
  role: UserRole;
  expires_in_hours: InviteExpiryHours;
}

export interface InvitationVerifyResponse {
  message: string;
  email_verified: boolean;
  password_setup_required: boolean;
}

export interface InvitationAcceptResponse extends SessionTokenResponse {
  message: string;
}

export interface AuditLog {
  id: string;
  actor_user_id: string | null;
  target_user_id: string | null;
  action: string;
  details: Record<string, unknown> | null;
  created_at: string;
}

export interface AuditLogListResponse {
  total: number;
  limit: number;
  offset: number;
  logs: AuditLog[];
}

export interface Workspace {
  id: string;
  tenant_id: string;
  name: string;
  description: string | null;
  created_by: string | null;
  created_at: string;
  archived_at: string | null;
}

export interface WorkspaceMember {
  workspace_id: string;
  user_id: string;
  tenant_id: string;
  workspace_role: WorkspaceRole;
  added_by_user_id: string | null;
  added_at: string;
}

export interface SnipLink {
  id: string;
  tenant_id: string;
  workspace_id: string;
  created_by: string;
  destination_url: string;
  short_code: string;
  is_custom_alias: boolean;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface LinkShare {
  id: string;
  link_id: string;
  user_id: string;
  shared_by: string;
  tenant_id: string;
  expires_at: string;
  created_at: string;
}

export interface CachedInviteMeta {
  invitationId: string;
  userId: string;
  email: string;
  fullName: string;
  role: UserRole;
  expiryHours: InviteExpiryHours;
  createdAt: string;
  revoked?: boolean;
  expired?: boolean;
}

export interface KnownUserEntry {
  id: string;
  full_name: string;
  email: string;
  role?: string;
}
