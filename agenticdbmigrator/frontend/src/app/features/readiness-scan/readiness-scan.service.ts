import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';

export interface ReadinessScore {
  complexity: 'low' | 'medium' | 'high';
  risk: 'green' | 'amber' | 'red';
  headline: string;
  signals: {
    tables_count: number;
    fk_count: number;
    implied_relationships_count: number;
    orphaned_tables_count: number;
    suspect_joins_count: number;
    sp_count: number;
    fk_density: number;
  };
  executive_narrative?: string;
  remediation_plan?: { priority: number, title: string, impact: string, rationale: string }[];
}

export interface ReadinessReport {
  score: ReadinessScore;
  suspect_joins: any[]; // we'll use JoinMismatch here later
  orphaned_tables: any[];
  hidden_relationships: any[];
  telemetry_id?: string;
  scan_id?: string;
}

export interface ScanConnectionConfig {
  host: string;
  port: number;
  database: string;
  username?: string;
  password?: string;
}

@Injectable({
  providedIn: 'root'
})
export class ReadinessScanService {
  private http = inject(HttpClient);
  private apiUrl = `${environment.apiUrl}/scan`;

  /**
   * Start a scan. Returns a scan_id immediately; the scan runs in the background and the
   * result arrives via the `scan:complete` socket event or `getScan()`. (Epic 13.3)
   */
  runScan(config: ScanConnectionConfig): Observable<{ data: { scan_id: string; status: string } }> {
    return this.http.post<{ data: { scan_id: string; status: string } }>(this.apiUrl, config);
  }

  /** Poll a scan's persisted result — reliable fallback if the socket event is missed. */
  getScan(scanId: string): Observable<{ data: ReadinessReport & { status: string } }> {
    return this.http.get<{ data: ReadinessReport & { status: string } }>(`${this.apiUrl}/${scanId}`);
  }

  shareReport(report: ReadinessReport): Observable<{ data: { token: string } }> {
    return this.http.post<{ data: { token: string } }>(`${this.apiUrl}/share`, { report });
  }

  getSharedReport(token: string): Observable<{ data: ReadinessReport }> {
    return this.http.get<{ data: ReadinessReport }>(`${this.apiUrl}/shared/${token}`);
  }

  exportPdf(report: ReadinessReport): Observable<Blob> {
    return this.http.post(`${this.apiUrl}/export/pdf`, { report }, { responseType: 'blob' });
  }

  markConverted(telemetryId: string): Observable<{ status: string }> {
    return this.http.post<{ status: string }>(`${this.apiUrl}/telemetry/${telemetryId}/convert`, {});
  }

  /**
   * Convert a scan into a real guided migration: seed the scanned connection server-side
   * and start the analysis pipeline. Returns the new migration session_id. (Epic 13.1)
   */
  convertToMigration(
    config: ScanConnectionConfig,
    scanId?: string,
    telemetryId?: string,
  ): Observable<{ data: { status: string; session_id: string } }> {
    return this.http.post<{ data: { status: string; session_id: string } }>(
      `${this.apiUrl}/convert`,
      { config, scan_id: scanId, telemetry_id: telemetryId },
    );
  }

  getAggregateMetrics(): Observable<any> {
    return this.http.get<any>(`${this.apiUrl}/telemetry/aggregate`);
  }
}
