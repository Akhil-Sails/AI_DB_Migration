export interface ValidationDiscrepancy {
  pk: unknown;
  field: string;
  sql_value: unknown;
  es_value: unknown;
}

export interface IndexValidationResult {
  indexName: string;
  sourceTables: string[];
  sqlRowCount: number;
  esDocCount: number;
  countMatch: boolean;
  spotCheckTotal: number;
  spotCheckPassed: number;
  spotCheckFailed: number;
  discrepancies: ValidationDiscrepancy[];
}

export interface ValidationReport {
  sessionId: string;
  generatedAt: string;
  overallPass: boolean;
  totalIndexes: number;
  indexesPassed: number;
  indexesFailed: number;
  totalRowsValidated: number;
  spotCheckSampleSize: number;
  results: IndexValidationResult[];
}
