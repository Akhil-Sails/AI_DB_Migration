export type MappingReviewStatus = 'pending_review' | 'changes_requested' | 'approved' | 'rejected';

export type MappingConfidence = 'high' | 'medium' | 'low';

export interface MappingFieldEvidence {
  is_heuristic: boolean;
  details: string[];
}

export interface MappingFieldType {
  type: string;
  properties?: Record<string, MappingFieldType>;
  evidence?: MappingFieldEvidence;
}

export interface MappingVersionContent {
  cluster_id?: number;
  mapping?: { properties?: Record<string, MappingFieldType> };
  reasoning?: string;
  confidence?: MappingConfidence;
}

export interface MappingDiff {
  added?: Record<string, unknown>;
  removed?: Record<string, unknown>;
  changed?: Record<string, { from: unknown; to: unknown }>;
}

export interface MappingProposal {
  id: string;
  mappingId: string;
  sessionId: string | null;
  versionNumber: number;
  content: MappingVersionContent;
  previousContent: MappingVersionContent | null;
  diffFromPrevious: MappingDiff | null;
  status: MappingReviewStatus;
  feedback: string | null;
  createdAt: string;
}

export function formatMappingName(mappingId: string): string {
  return `Mapping ${mappingId.slice(0, 8)}`;
}
