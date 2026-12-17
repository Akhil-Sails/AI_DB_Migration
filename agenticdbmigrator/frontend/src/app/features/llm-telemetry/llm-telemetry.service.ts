import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, map } from 'rxjs';
import { environment } from '../../../environments/environment';

export interface LlmCallLog {
  id: string;
  session_id: string;
  call_type: string;
  provider: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  duration_ms: number;
  created_at: string;
}

export interface LlmCallLogListResponse {
  calls: LlmCallLog[];
  total: number;
  offset: number;
  limit: number;
}

export interface BreakdownItem {
  call_type?: string;
  provider?: string;
  model?: string;
  session_id?: string;
  project_id?: string;
  project_name?: string;
  calls: number;
  cost_usd: number;
  input_tokens: number;
  output_tokens: number;
}

export interface LlmTelemetrySummary {
  total_calls: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_cost_usd: number;
  by_call_type: BreakdownItem[];
  by_provider: BreakdownItem[];
  by_project: BreakdownItem[];
  by_session: BreakdownItem[];
}

@Injectable({ providedIn: 'root' })
export class LlmTelemetryService {
  private http = inject(HttpClient);

  getCalls(limit = 100, offset = 0, projectId?: string): Observable<LlmCallLogListResponse> {
    let url = `${environment.apiUrl}/api/llm-telemetry/calls?limit=${limit}&offset=${offset}`;
    if (projectId) url += `&project_id=${projectId}`;
    return this.http.get<LlmCallLogListResponse>(url);
  }

  getSummary(projectId?: string): Observable<LlmTelemetrySummary> {
    let url = `${environment.apiUrl}/api/llm-telemetry/summary`;
    if (projectId) url += `?project_id=${projectId}`;
    return this.http.get<LlmTelemetrySummary>(url);
  }
}
