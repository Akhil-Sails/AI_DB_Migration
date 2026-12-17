import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';
import { environment } from '../../../environments/environment';
import {
  IndexValidationResult,
  ValidationDiscrepancy,
  ValidationReport,
} from '../../shared/models/validation-report.model';

export type ValidationExportFormat = 'json' | 'pdf';

export interface MigrationSummary {
  tablesTotal: number;
  tablesComplete: number;
  rowsMigrated: number;
}

function _summaryToModel(raw: any): MigrationSummary {
  return {
    tablesTotal: raw.tables_total ?? 0,
    tablesComplete: raw.tables_complete ?? 0,
    rowsMigrated: raw.rows_migrated ?? 0,
  };
}

function _discrepancyToModel(raw: any): ValidationDiscrepancy {
  return {
    pk: raw.pk,
    field: raw.field,
    sql_value: raw.sql_value,
    es_value: raw.es_value,
  };
}

function _resultToModel(raw: any): IndexValidationResult {
  return {
    indexName: raw.index_name,
    sourceTables: raw.source_tables ?? [],
    sqlRowCount: raw.sql_row_count,
    esDocCount: raw.es_doc_count,
    countMatch: raw.count_match,
    spotCheckTotal: raw.spot_check_total,
    spotCheckPassed: raw.spot_check_passed,
    spotCheckFailed: raw.spot_check_failed,
    discrepancies: (raw.discrepancies ?? []).map(_discrepancyToModel),
  };
}

function _reportToModel(raw: any): ValidationReport {
  return {
    sessionId: raw.session_id,
    generatedAt: raw.generated_at,
    overallPass: raw.overall_pass,
    totalIndexes: raw.total_indexes,
    indexesPassed: raw.indexes_passed,
    indexesFailed: raw.indexes_failed,
    totalRowsValidated: raw.total_rows_validated,
    spotCheckSampleSize: raw.spot_check_sample_size,
    results: (raw.results ?? []).map(_resultToModel),
  };
}

@Injectable({ providedIn: 'root' })
export class ValidationReportService {
  private http = inject(HttpClient);
  private base = environment.apiUrl;

  getReport(sessionId: string): Observable<ValidationReport> {
    return this.http
      .get<{ data: any }>(`${this.base}/api/validation/report`, {
        params: { session_id: sessionId },
      })
      .pipe(map((r) => _reportToModel(r.data)));
  }

  getMigrationSummary(sessionId: string): Observable<MigrationSummary> {
    return this.http
      .get<{ data: any }>(`${this.base}/api/migration/progress`, {
        params: { session_id: sessionId },
      })
      .pipe(map((r) => _summaryToModel(r.data)));
  }

  exportReport(sessionId: string, format: ValidationExportFormat): Observable<Blob> {
    return this.http.get(`${this.base}/api/validation/report/export`, {
      params: { session_id: sessionId, format },
      responseType: 'blob',
    });
  }

  triggerDownload(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }
}
