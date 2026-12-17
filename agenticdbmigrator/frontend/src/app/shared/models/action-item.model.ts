export type ActionItemRole = 'developer' | 'tech_lead';

export type ActionItemStatus =
  | 'pending_approval'
  | 'approved'
  | 'changes_requested'
  | 'confirmed'
  | 'resolved';

export interface ActionItem {
  id: string;
  sessionId: string;
  status: ActionItemStatus;
  role: ActionItemRole;
  description: string;
  tableName?: string;
  stage: string;
  createdAt: string;
  updatedAt: string;
}
