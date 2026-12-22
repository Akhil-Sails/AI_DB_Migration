import { Component, Input, Output, EventEmitter, computed, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { DestinationService } from '../../../core/services/destination.service';
import { ProjectCard } from '../portfolio.component';
import { environment } from '../../../../environments/environment';
import { SessionLogComponent } from '../../../layout/session-log.component';

type Values = Record<string, string | number | boolean | string[]>;
type Settings = Record<string, Values>;

interface MigrationDetails {
  name: string;
  source_engine: string;
  target_engine: string;
  created_at: string;
  status: string;
  stage: string | null;
  progress: number;
  pending_items: number;
  last_deployed_at: string | null;
  active_session_id: string | null;
  runs: { id: string; status: string; session_id: string | null; created_at: string }[];
  own_settings: boolean;
  settings: Settings;
}

interface Field { key: string; label: string; type: 'text' | 'number' | 'secret' | 'check' | 'list' | 'provider'; hint?: string }
interface Section { key: string; title: string; test?: 'sqlserver' | 'postgresql' | 'elasticsearch' | 'llm'; fields: Field[] }

const PROVIDERS = ['groq', 'openai', 'anthropic', 'llama_cpp', 'vertex_ai'];

@Component({
  selector: 'app-portfolio-card',
  standalone: true,
  imports: [CommonModule, SessionLogComponent],
  templateUrl: './portfolio-card.component.html',
  styleUrls: ['./portfolio-card.component.scss']
})
export class PortfolioCardComponent {
  @Input({ required: true }) project!: ProjectCard;
  @Output() deleteProject = new EventEmitter<string>();

  private router = inject(Router);
  private http = inject(HttpClient);
  private dest = inject(DestinationService);

  readonly providers = PROVIDERS;
  confirmingDelete = signal(false);
  viewing = signal(false);
  details = signal<MigrationDetails | null>(null);
  draft = signal<Settings>({});
  viewError = signal(false);
  saving = signal(false);
  saveMsg = signal<{ ok: boolean; text: string } | null>(null);
  testing = signal<string | null>(null);
  testResult = signal<Record<string, { ok: boolean; text: string }>>({});
  private saved = signal('{}');

  /** True once anything differs from what is stored. */
  readonly dirty = computed(() => JSON.stringify(this.draft()) !== this.saved());

  /** Sections shown, in order. The destination is the engine this migration writes to. */
  readonly sections = computed<Section[]>(() => {
    const pg = (this.details()?.target_engine ?? this.project.target_engine).toLowerCase() === 'postgresql';
    const host: Field[] = [
      { key: 'host', label: 'Host', type: 'text' },
      { key: 'port', label: 'Port', type: 'number' },
    ];
    return [
      { key: 'sqlserver', title: 'Source database (SQL Server)', test: 'sqlserver', fields: [
        ...host, { key: 'database', label: 'Database', type: 'text' }, { key: 'username', label: 'Username', type: 'text' },
        { key: 'password', label: 'Password', type: 'secret' }, { key: 'encrypt', label: 'Encrypt connection', type: 'check' },
        { key: 'driver', label: 'ODBC driver', type: 'text', hint: 'blank = newest installed' },
      ] },
      pg
        ? { key: 'pg', title: 'Destination database (PostgreSQL)', test: 'postgresql', fields: [
            ...host, { key: 'database', label: 'Database', type: 'text' }, { key: 'schema_name', label: 'Schema', type: 'text' },
            { key: 'username', label: 'Username', type: 'text' }, { key: 'password', label: 'Password', type: 'secret' },
          ] }
        : { key: 'elasticsearch', title: 'Destination (Elasticsearch)', test: 'elasticsearch', fields: [
            ...host, { key: 'index_prefix', label: 'Index prefix', type: 'text' },
            { key: 'username', label: 'Username', type: 'text' }, { key: 'password', label: 'Password', type: 'secret' },
          ] },
      { key: 'llm', title: 'LLM', test: 'llm', fields: [
        { key: 'provider', label: 'Provider', type: 'provider' }, { key: 'api_key', label: 'API key', type: 'secret' },
        { key: 'model', label: 'Model', type: 'text', hint: 'blank = provider default' },
        { key: 'copilot_model', label: 'Copilot model', type: 'text' }, { key: 'base_url', label: 'Base URL', type: 'text' },
        { key: 'credentials_path', label: 'Credentials path', type: 'text' },
        { key: 'gcp_project', label: 'GCP project', type: 'text' }, { key: 'gcp_location', label: 'GCP location', type: 'text' },
      ] },
      { key: 'migration', title: 'Migration settings', fields: [
        { key: 'batch_size', label: 'Batch size', type: 'number' },
        { key: 'spot_check_sample_size', label: 'Spot-check sample size', type: 'number' },
        { key: 'migration_concurrency', label: 'Tables in parallel', type: 'number' },
        { key: 'checkpoint_interval', label: 'Checkpoint every N batches', type: 'number' },
        { key: 'max_batch_bytes', label: 'Max batch bytes', type: 'number' },
        { key: 'migration_shard_count', label: 'Shards per table', type: 'number' },
      ] },
      { key: 'code_insight', title: 'Code repository analysis', fields: [
        { key: 'repo_path', label: 'Repository path', type: 'text', hint: 'blank = database-only migration' },
        { key: 'file_types', label: 'File types', type: 'list', hint: 'comma separated' },
        { key: 'enabled', label: 'Enabled', type: 'check' },
      ] },
    ];
  });

  goToCommandCenter() {
    if (this.project.active_session_id) {
      this.dest.set(this.project.target_engine.toLowerCase() === 'postgresql' ? 'postgresql' : 'elasticsearch');
      this.router.navigate(['/dashboard'], { queryParams: { session_id: this.project.active_session_id } });
    }
  }

  onViewClick(event: Event) {
    event.stopPropagation();
    this.viewing.set(true);
    this.viewError.set(false);
    this.saveMsg.set(null);
    this.testResult.set({});
    this.http.get<{ data: MigrationDetails }>(`${environment.apiUrl}/api/projects/${this.project.id}/config`).subscribe({
      next: (res) => {
        this.details.set(res.data);
        this.draft.set(structuredClone(res.data.settings));
        this.saved.set(JSON.stringify(this.draft()));
      },
      error: () => this.viewError.set(true),
    });
  }

  closeView(event?: Event) {
    event?.stopPropagation();
    this.viewing.set(false);
  }

  value(section: string, key: string): string | number | boolean {
    const v = this.draft()[section]?.[key];
    return Array.isArray(v) ? v.join(', ') : (v ?? '');
  }

  hasSecret(section: string, key: string): boolean {
    return !!this.draft()[section]?.['has_' + key];
  }

  set(section: string, field: Field, raw: string | boolean) {
    // A cleared number box is left as typed (the server refuses it) rather than saved as 0.
    const v = field.type === 'number' ? (raw === '' ? '' : Number(raw)) : field.type === 'list' ? String(raw).split(',').map((x) => x.trim()).filter(Boolean) : raw;
    this.draft.update((d) => ({ ...d, [section]: { ...d[section], [field.key]: v } }));
    this.testResult.update((r) => { const { [section]: _drop, ...rest } = r; return rest; });
  }

  /** The draft as the server wants it: no flags, and a secret field left blank keeps the stored secret. */
  private payload(section: string): Values {
    return Object.fromEntries(Object.entries(this.draft()[section] ?? {}).filter(([k]) => !k.startsWith('has_')));
  }

  save() {
    this.saving.set(true);
    this.saveMsg.set(null);
    const settings = Object.fromEntries(Object.keys(this.draft()).map((s) => [s, this.payload(s)]));
    this.http.put<{ data: { settings: Settings } }>(`${environment.apiUrl}/api/projects/${this.project.id}/connections`, { settings }).subscribe({
      next: (res) => {
        this.draft.set(structuredClone(res.data.settings));
        this.saved.set(JSON.stringify(this.draft()));
        this.details.update((d) => (d ? { ...d, own_settings: true, settings: res.data.settings } : d));
        this.saveMsg.set({ ok: true, text: 'Saved. This migration now uses these settings.' });
        this.saving.set(false);
      },
      error: (e) => {
        this.saveMsg.set({ ok: false, text: typeof e?.error?.detail === 'string' ? e.error.detail : 'Could not save these settings.' });
        this.saving.set(false);
      },
    });
  }

  test(section: Section) {
    if (!section.test) return;
    this.testing.set(section.key);
    this.http
      .post<{ data: { success: boolean; message: string } }>(`${environment.apiUrl}/api/projects/${this.project.id}/connections/test`, {
        type: section.test,
        config: this.payload(section.key),
      })
      .subscribe({
        next: (r) => this.finishTest(section.key, r.data.success, r.data.message),
        error: (e) => this.finishTest(section.key, false, typeof e?.error?.detail === 'string' ? e.error.detail : 'Test failed'),
      });
  }

  private finishTest(key: string, ok: boolean, text: string) {
    this.testing.set(null);
    this.testResult.update((r) => ({ ...r, [key]: { ok, text } }));
  }

  onDeleteClick(event: Event) {
    event.stopPropagation();
    this.confirmingDelete.set(true);
  }

  onDeleteConfirm(event: Event) {
    event.stopPropagation();
    this.deleteProject.emit(this.project.id);
    this.confirmingDelete.set(false);
  }

  onDeleteCancel(event: Event) {
    event.stopPropagation();
    this.confirmingDelete.set(false);
  }
}
