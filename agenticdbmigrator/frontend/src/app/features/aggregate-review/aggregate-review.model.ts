export interface ProposedAggregate {
  id: string;
  cluster_id: number | string;
  aggregate_root: string;
  owned_tables: string[];
  index_name: string;
  reasoning: string | null;
  skip: boolean;
  status?: string;
  orphaned?: boolean;
  isolation_reason?: string;
}

export interface AggregateEdit {
  id: string;
  aggregate_root?: string;
  owned_tables?: string[];
  index_name?: string;
  skip?: boolean;
}

export interface AggregateApproveRequest {
  session_id: string;
  aggregates: AggregateEdit[];
  notes: string[];
}
