import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, map } from 'rxjs';
import { environment } from '../../../environments/environment';

export interface AnalysisStarted {
  status: string;
  session_id: string;
}

export interface SqlServerConfig {
  host: string;
  port: number;
  database: string;
  username: string;
  password: string;
  encrypt: boolean;
}

export interface ElasticsearchConfig {
  host: string;
  port: number;
  indexPrefix: string;
  username: string;
  password: string;
}

export interface LlmConfig {
  provider: string;
  apiKey: string;
  model: string;
  baseUrl?: string;
  credentialsPath?: string;
  gcpProject?: string;
  gcpLocation?: string;
}

export interface MigrationConfig {
  batchSize: number;
  spotCheckSampleSize: number;
  shardCount: number;
}

export interface ConnectionTestResult {
  success: boolean;
  message: string;
}

export interface LlmConfigResponse {
  provider: string;
  model: string;
  copilot_model: string;
  base_url: string;
  credentials_path: string;
  gcp_project: string;
  gcp_location: string;
  has_api_key: boolean;
}

export interface MigrationConfigResponse {
  batch_size: number;
  spot_check_sample_size: number;
  migration_concurrency: number;
  checkpoint_interval: number;
  max_batch_bytes: number;
  migration_shard_count: number;
}

export interface CodeInsightConfig {
  repo_path: string;
  file_types: string[];
  enabled: boolean;
}

export interface TestScanResult {
  valid: boolean;
  cs_count: number;
  edmx_count: number;
  error: string | null;
}

@Injectable({ providedIn: 'root' })
export class SettingsService {
  private http = inject(HttpClient);

  getSqlServerConfig(): Observable<{
    host: string; port: number; database: string; username: string;
    has_password: boolean; is_configured: boolean; encrypt: boolean;
  }> {
    return this.http
      .get<{ data: any }>(`${environment.apiUrl}/api/connections/sqlserver`)
      .pipe(map((res) => res.data));
  }

  saveSqlServer(config: SqlServerConfig): Observable<void> {
    return this.http.put<void>(`${environment.apiUrl}/api/connections/sqlserver`, config);
  }

  saveElasticsearch(config: ElasticsearchConfig): Observable<void> {
    return this.http.put<void>(`${environment.apiUrl}/api/connections/elasticsearch`, {
      host: config.host,
      port: config.port,
      index_prefix: config.indexPrefix,
      username: config.username,
      password: config.password,
    });
  }

  getPgConfig(): Observable<any> {
    return this.http.get<{ data: any }>(`${environment.apiUrl}/api/pg/connection`).pipe(map((res) => res.data));
  }

  savePgConfig(c: { host: string; port: number; database: string; schemaName: string; username: string; password: string }): Observable<void> {
    return this.http.put<void>(`${environment.apiUrl}/api/pg/connection`, {
      host: c.host, port: c.port, database: c.database, schema_name: c.schemaName, username: c.username, password: c.password,
    });
  }

  testPgConnection(): Observable<any> {
    return this.http.post<{ data: any }>(`${environment.apiUrl}/api/pg/connection/test`, {}).pipe(map((res) => res.data));
  }

  getLlmConfig(): Observable<LlmConfigResponse> {
    return this.http
      .get<{ data: LlmConfigResponse }>(`${environment.apiUrl}/api/connections/llm`)
      .pipe(map((res) => res.data));
  }

  saveLlm(config: LlmConfig): Observable<void> {
    return this.http.put<void>(`${environment.apiUrl}/api/connections/llm`, {
      provider: config.provider,
      api_key: config.apiKey,
      model: config.model,
      base_url: config.baseUrl ?? '',
      credentials_path: config.credentialsPath ?? '',
      gcp_project: config.gcpProject ?? '',
      gcp_location: config.gcpLocation ?? '',
    });
  }

  getMigrationConfig(): Observable<MigrationConfigResponse> {
    return this.http
      .get<{ data: MigrationConfigResponse }>(`${environment.apiUrl}/api/connections/migration`)
      .pipe(map((res) => res.data));
  }

  saveMigration(config: MigrationConfig): Observable<void> {
    return this.http.put<void>(`${environment.apiUrl}/api/connections/migration`, {
      batch_size: config.batchSize,
      spot_check_sample_size: config.spotCheckSampleSize,
      migration_shard_count: config.shardCount,
    });
  }

  testConnection(type: 'sqlserver' | 'elasticsearch'): Observable<ConnectionTestResult> {
    return this.http
      .post<{ data: ConnectionTestResult }>(`${environment.apiUrl}/api/connections/test`, { type })
      .pipe(map((res) => res.data));
  }

  /** Tests the form's values as typed; nothing is saved, so the global defaults stay as they are. */
  testDraft(type: 'sqlserver' | 'elasticsearch' | 'postgresql', config: unknown): Observable<{ success: boolean; message: string }> {
    return this.http
      .post<{ data: { success: boolean; message: string } }>(`${environment.apiUrl}/api/projects/connections/test`, { type, config })
      .pipe(map((res) => res.data));
  }

  /** Creates the migration project (only called once the user has confirmed). `settings` is kept by that migration only. */
  createProject(body: { name: string; source_engine: string; target_engine: string; config: unknown; settings?: unknown }): Observable<{ id: string }> {
    return this.http
      .post<{ data: { id: string } }>(`${environment.apiUrl}/api/projects`, body)
      .pipe(map((res) => res.data));
  }

  startAnalysis(projectId?: string, targetEngine?: string): Observable<AnalysisStarted> {
    const body = { ...(projectId && { project_id: projectId }), ...(targetEngine && { target_engine: targetEngine }) };
    return this.http
      .post<{ data: AnalysisStarted }>(`${environment.apiUrl}/api/schema/analyze`, body)
      .pipe(map((res) => res.data));
  }

  getCodeInsightConfig(): Observable<CodeInsightConfig> {
    return this.http
      .get<{ data: CodeInsightConfig }>(`${environment.apiUrl}/api/settings/code-insight`)
      .pipe(map((res) => res.data));
  }

  saveCodeInsight(config: CodeInsightConfig): Observable<void> {
    return this.http.put<void>(`${environment.apiUrl}/api/settings/code-insight`, config);
  }

  testScan(config: CodeInsightConfig): Observable<TestScanResult> {
    return this.http
      .post<{ data: TestScanResult }>(`${environment.apiUrl}/api/settings/test-scan`, config)
      .pipe(map((res) => res.data));
  }
}
