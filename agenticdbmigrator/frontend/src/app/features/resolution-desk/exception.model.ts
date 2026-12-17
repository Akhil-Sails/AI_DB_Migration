export interface ExceptionAction {
  key: string;
  label: string;
  intent: 'primary' | 'danger' | 'neutral';
  needs: 'none' | 'text' | 'fields';
}

export interface ExceptionResponse {
  id: string;
  source: 'mapping' | 'implied_relationship' | 'join_validation' | 'action_item' | 'error';
  type: string;
  session_id: string;
  native_id: string;
  title: string;
  detail: string;
  severity: 'high' | 'medium' | 'low';
  state: 'open' | 'in_progress' | 'resolved';
  resolution: string | null;
  editor_kind: 'mapping_diff' | 'code_diff' | 'text';
  created_at: string;
  actions: ExceptionAction[];
}
