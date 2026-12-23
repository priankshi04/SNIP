import { apiRequest } from './client';

/** FR-RP7: big CSV exports of a links list are built in the background, like a report. */
export async function requestLinksExport(workspaceId?: string | null): Promise<void> {
  await apiRequest('/reports', {
    method: 'POST',
    body: { kind: 'links_export', format: 'csv', workspace_id: workspaceId || null },
  });
}
