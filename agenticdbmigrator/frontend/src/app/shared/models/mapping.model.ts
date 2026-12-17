export type MappingStatus =
  | 'analyzing'
  | 'proposed'
  | 'under_review'
  | 'approved'
  | 'migrating'
  | 'migrated'
  | 'validated'
  | 'flagged'
  | 'error';

export interface MappingVersion {
  id: string;
  mappingId: string;
  versionNumber: number;
  content: Record<string, unknown>;
  diffFromPrevious?: Record<string, unknown>;
  createdAt: string;
}

export interface Mapping {
  id: string;
  tableId: string;
  status: MappingStatus;
  latestVersion?: MappingVersion;
}
