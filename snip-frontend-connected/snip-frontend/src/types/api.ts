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

export type InviteStatus = 'SENT' | 'EXPIRED' | 'REVOKED';

export interface AdminUser {
  id: string;
  full_name: string;
  email: string;
  role: UserRole;
  status: UserStatus;
  is_email_verified: boolean;
  last_login_at: string | null;
  created_at: string;
  /** Latest invite for people who have not joined yet; null once active. */
  invite_status: InviteStatus | null;
  invitation_id: string | null;
  invite_expires_at: string | null;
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

export interface EmailLogItem {
  id: number;
  event_id: string;
  to: string;
  template: string;
  priority: number;
  attempt: number;
  max_attempts: number;
  last_response: string | null;
  next_try_at: string | null;
  status: 'queued' | 'retrying' | 'sent' | 'failed';
  sent_at: string | null;
  created_at: string;
  retryable: boolean;
}

export interface EmailLogResponse {
  total: number;
  failed: number;
  limit: number;
  offset: number;
  items: EmailLogItem[];
}

export interface AppNotification {
  id: number;
  type: string;
  title: string;
  body: string | null;
  link: string | null;
  read: boolean;
  read_at: string | null;
  created_at: string;
}

export interface NotificationList {
  total: number;
  unread: number;
  limit: number;
  offset: number;
  items: AppNotification[];
}

export interface NotificationPreference {
  event_type: string;
  label: string;
  description: string;
  in_app: boolean;
  email: boolean;
}

export interface NotificationPreferences {
  items: NotificationPreference[];
  always_on: { key: string; label: string; description: string }[];
}

export interface ReportRow {
  id: string;
  kind: 'analytics' | 'links_export';
  format: 'pdf' | 'csv';
  status: 'queued' | 'running' | 'ready' | 'failed';
  progress: number;
  workspace_id: string | null;
  range_start: string;
  range_end: string;
  email_me: boolean;
  file_name: string | null;
  file_size: number | null;
  error: string | null;
  attempt: number;
  created_at: string;
  finished_at: string | null;
  expires_at: string | null;
  expired: boolean;
  download_url: string | null;
  scheduled: boolean;
}

export interface ReportList {
  total: number;
  limit: number;
  offset: number;
  items: ReportRow[];
}

export interface ReportScheduleRow {
  id: string;
  workspace_id: string | null;
  format: 'pdf' | 'csv';
  range_days: number;
  weekday: number;
  hour: number;
  minute: number;
  email_me: boolean;
  last_run_on: string | null;
}

export interface HealthQueue {
  name: string;
  kind: 'work' | 'retry' | 'dead-letter' | 'other';
  ready: number;
  unacked: number;
  total: number;
  consumers: number;
  in_rate: number;
  ack_rate: number;
  dlq: number | null;
  state: 'ok' | 'warning';
  reasons: string[];
}

export interface SystemHealth {
  available: boolean;
  error?: string;
  checked_at?: number;
  totals: {
    in_rate: number;
    ack_rate: number;
    consumers: number;
    dead_letters: number;
    backlog: number;
  } | null;
  queues: HealthQueue[];
  warnings: { queue: string; kind: string; message: string }[];
  depth_queue: string;
  depth_series: { t: number; ready: number }[];
}

export interface Workspace {
  id: string;
  tenant_id: string;
  name: string;
  description: string | null;
  created_by: string | null;
  created_at: string;
  archived_at: string | null;
  link_count?: number;
  member_count?: number;
  coordinator_name?: string | null;
  my_role?: string | null;
  skipped_members?: string[];
}

export interface WorkspaceMember {
  workspace_id: string;
  workspace_name: string;
  user_id: string;
  full_name: string;
  email: string;
  company_role: UserRole;
  workspace_role: WorkspaceRole;
  added_by_user_id: string | null;
  added_at: string;
}

/** Search result when a Coordinator adds people by name or email. */
export interface EligiblePerson {
  user_id: string;
  full_name: string;
  email: string;
  company_role: 'MEMBER' | 'VIEWER';
}

export interface SnipLink {
  id: string;
  tenant_id: string;
  workspace_id: string;
  created_by: string;
  owner_name: string | null;
  owner_disabled?: boolean;
  destination_url: string;
  short_code: string;
  is_custom_alias: boolean;
  title?: string | null;
  tags?: string[];
  click_count?: number;
  deleted_at: string | null;
  purge_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface LinkStats {
  link_id: string;
  days: number;
  total_clicks: number;
  clicks_in_range: number;
  unique_visitors: number;
  by_day: { date: string; clicks: number }[];
  top_referrers: { name: string; clicks: number }[];
  devices: { name: string; clicks: number }[];
  countries: { name: string; clicks: number }[];
}

export interface RedirectTrace {
  short_url: string;
  steps: { name: string; ok: boolean; detail: string }[];
  counted_as_click: boolean;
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

/** One person in "Who can see this link" (Option B). */
export interface LinkShareDetail {
  share_id: string;
  user_id: string;
  full_name: string;
  email: string;
  shared_by: string;
  shared_by_name: string;
  expires_at: string;
  created_at: string;
}

/** Share-picker row; ineligible rows are shown greyed out with a reason. */
export interface ShareCandidate {
  user_id: string;
  full_name: string;
  email: string;
  role: UserRole;
  status: UserStatus;
  eligible: boolean;
  reason: string | null;
}

/** One row of the Viewer's "Shared with me" page. */
export interface SharedWithMeRow {
  share_id: string;
  link: SnipLink;
  workspace_name: string | null;
  shared_by_name: string;
  shared_at: string;
  expires_at: string;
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

export interface OwnerCandidate {
  user_id: string;
  full_name: string;
  email: string;
  role: string;
}

export interface BulkResult {
  action: string;
  done: number;
  skipped: { link_id: string; reason: string }[];
}

export interface TagCount {
  tag: string;
  count: number;
}

/** One line of a link's Activity list (owner and Coordinator only). */
export interface ActivityItem {
  id: string;
  actor_name: string;
  action: string;
  details: Record<string, unknown> | null;
  created_at: string;
}

export interface LockedPerson {
  user_id: string;
  full_name: string;
  email: string;
  role: string;
  is_you: boolean;
}

export interface SharedViewer {
  user_id: string;
  full_name: string;
  email: string;
  status: string;
  links: {
    link_id: string;
    short_code: string;
    title: string | null;
    shared_by_name: string;
    expires_at: string;
  }[];
}

export interface PeopleOverview {
  locked: LockedPerson[];
  shared_viewers: SharedViewer[];
}
