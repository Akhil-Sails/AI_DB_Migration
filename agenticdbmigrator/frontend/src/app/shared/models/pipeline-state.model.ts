export type PipelineStage =
  | 'CONNECT'
  | 'ANALYZE'
  | 'COMPARE'
  | 'MAP'
  | 'CODE_INSIGHT'
  | 'CODE_INSIGHT_REVIEW'
  | 'CODE_INSIGHT_REVIEWED'
  | 'CLARIFY'
  | 'AGGREGATE_DISCOVERY'
  | 'AGGREGATE_REVIEW'
  | 'AGGREGATE_REVIEWED'
  | 'PROPOSE'
  | 'REVIEW'
  | 'APPROVE'
  | 'MIGRATE'
  | 'VALIDATE'
  | 'COMPLETE';

export interface PipelineState {
  sessionId: string;
  currentStage: PipelineStage;
  startedAt?: string;
  updatedAt?: string;
}
