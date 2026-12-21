import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { ReactiveFormsModule, FormControl, FormGroup, Validators } from '@angular/forms';
import { Router, ActivatedRoute } from '@angular/router';
import { merge, of, switchMap, tap } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { SpinnerComponent } from '../../shared/components/spinner/spinner.component';
import { PipelineService } from '../../core/services/pipeline.service';
import { DestinationService } from '../../core/services/destination.service';
import { SettingsService, type CodeInsightConfig } from './settings.service';
import { SocketService } from '../../core/services/socket.service';
import { DashboardService } from '../dashboard/dashboard.service';

export type TestState = 'idle' | 'testing' | 'success' | 'saved' | 'error';
export type ScanState = 'idle' | 'scanning' | 'success' | 'error';
type SavedSection = 'sqlserver' | 'elasticsearch' | 'postgresql' | 'llm' | 'migration' | 'code_insight' | null;

@Component({
  selector: 'app-settings',
  templateUrl: './settings.component.html',
  styleUrl: './settings.component.scss',
  imports: [ReactiveFormsModule, SpinnerComponent],
})
export class SettingsComponent {
  private settingsSvc = inject(SettingsService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  private destroyRef = inject(DestroyRef);
  private socket = inject(SocketService);
  private dashboardSvc = inject(DashboardService);

  private pipelineSvc = inject(PipelineService);
  readonly pipelineStage = this.pipelineSvc.currentStage;
  readonly isMidSession = computed(() => this.pipelineStage() !== 'CONNECT');

  readonly sqlForm = new FormGroup({
    host:     new FormControl('', { nonNullable: true, validators: Validators.required }),
    port:     new FormControl(1433, { nonNullable: true, validators: Validators.required }),
    database: new FormControl('', { nonNullable: true, validators: Validators.required }),
    username: new FormControl('', { nonNullable: true }),
    password: new FormControl('', { nonNullable: true }),
    // Off for an old SQL Server (2008) that cannot do TLS 1.2.
    encrypt:  new FormControl(true, { nonNullable: true }),
  });

  readonly esForm = new FormGroup({
    host:        new FormControl('', { nonNullable: true, validators: Validators.required }),
    port:        new FormControl(9200, { nonNullable: true, validators: Validators.required }),
    indexPrefix: new FormControl('migration', { nonNullable: true }),
    username:    new FormControl('', { nonNullable: true }),
    password:    new FormControl('', { nonNullable: true }),
  });

  readonly pgForm = new FormGroup({
    host:       new FormControl('', { nonNullable: true, validators: Validators.required }),
    port:       new FormControl(5432, { nonNullable: true, validators: Validators.required }),
    database:   new FormControl('', { nonNullable: true, validators: Validators.required }),
    schemaName: new FormControl('public', { nonNullable: true }),
    username:   new FormControl('', { nonNullable: true }),
    password:   new FormControl('', { nonNullable: true }),
  });

  // The destination choice lives in the browser; portfolio reads it when creating a project.
  private destSvc = inject(DestinationService);
  readonly destination = this.destSvc.engine;
  readonly pgTestState = signal<TestState>('idle');
  readonly pgTestMsg   = signal('');

  readonly llmForm = new FormGroup({
    provider:        new FormControl('groq', { nonNullable: true }),
    apiKey:          new FormControl('', { nonNullable: true }),
    model:           new FormControl('', { nonNullable: true }),
    baseUrl:         new FormControl('', { nonNullable: true }),
    credentialsPath: new FormControl('', { nonNullable: true }),
    gcpProject:      new FormControl('', { nonNullable: true }),
    gcpLocation:     new FormControl('', { nonNullable: true }),
  });

  readonly migrationForm = new FormGroup({
    batchSize:           new FormControl(1000, { nonNullable: true, validators: [Validators.required, Validators.min(1)] }),
    spotCheckSampleSize: new FormControl(50,   { nonNullable: true, validators: [Validators.required, Validators.min(1)] }),
    shardCount:          new FormControl(1,    { nonNullable: true, validators: [Validators.required, Validators.min(1)] }),
  });

  readonly codeInsightForm = new FormGroup({
    repoPath:    new FormControl('', { nonNullable: true }),
    scanCs:      new FormControl(true, { nonNullable: true }),
    scanEdmx:    new FormControl(true, { nonNullable: true }),
  });

  // Required before a migration can be created; the project does not exist until the user confirms.
  readonly migrationName = new FormControl('', { nonNullable: true, validators: Validators.required });
  readonly confirmOpen = signal(false);
  readonly starting = signal(false);
  private readonly formsTick = signal(0);
  private createdId?: string;

  readonly sqlTestState  = signal<TestState>('idle');
  readonly esTestState   = signal<TestState>('idle');
  readonly sqlTestMsg    = signal('');
  readonly esTestMsg     = signal('');
  readonly savedSection  = signal<SavedSection>(null);
  readonly showApiKey    = signal(false);
  readonly analysisError = signal<string | null>(null);
  readonly scanState     = signal<ScanState>('idle');
  readonly scanMsg       = signal('');

  // Tracks the form values at the time of the last successful test (or backend load).
  // Used to detect if the user has changed the form since testing — if so we reset
  // the test state so they know they should re-test.
  private _lastVerifiedValues: string | null = null;

  readonly canStartAnalysis = computed(
    () => this.sqlTestState() === 'success' || this.sqlTestState() === 'saved',
  );

  constructor() {
    merge(this.migrationName.valueChanges, this.pgForm.valueChanges, this.esForm.valueChanges)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe(() => this.formsTick.update((n) => n + 1));

    this.settingsSvc.getPgConfig()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (cfg) => {
          if (cfg?.host) {
            this.pgForm.patchValue(
              { host: cfg.host, port: cfg.port, database: cfg.database, schemaName: cfg.schema_name, username: cfg.username },
              { emitEvent: false },
            );
            this.formsTick.update((n) => n + 1);
          }
        },
        error: () => { /* nothing saved yet */ },
      });

    this.settingsSvc.getCodeInsightConfig()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (cfg) => {
          const fileTypes = cfg.file_types ?? [];
          this.codeInsightForm.patchValue(
            {
              repoPath: cfg.repo_path ?? '',
              scanCs:   fileTypes.includes('.cs'),
              scanEdmx: fileTypes.includes('.edmx'),
            },
            { emitEvent: false },
          );
        },
        error: () => { /* no saved config — form stays at defaults */ },
      });

    // Load saved credentials from backend so the user doesn't have to re-enter
    // every time they open Settings.
    this.settingsSvc.getSqlServerConfig()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (cfg) => {
          if (cfg.is_configured) {
            // Patch without emitting valueChanges so we don't trigger the
            // "form changed" reset below.
            this.sqlForm.patchValue(
              { host: cfg.host, port: cfg.port, database: cfg.database, username: cfg.username, encrypt: cfg.encrypt ?? true },
              { emitEvent: false },
            );
            // 'saved' state: credentials were stored and previously verified —
            // user can start analysis without re-testing (though re-test is recommended).
            this.sqlTestState.set('saved');
            this.sqlTestMsg.set(
              cfg.has_password
                ? 'Credentials saved — password is stored. Test to verify before proceeding.'
                : 'Credentials saved — password is not stored. Enter it below.',
            );
            this._lastVerifiedValues = JSON.stringify(this.sqlForm.getRawValue());
          }
        },
        error: () => { /* no saved config — forms stay empty, state stays idle */ },
      });

    // Load saved LLM/migration settings so the form reflects what's actually persisted
    // instead of always showing hardcoded defaults (batch size, shard count, provider, etc.
    // used to appear reset on every page load regardless of what was saved server-side —
    // there was no GET endpoint for either section, only PUT).
    this.settingsSvc.getLlmConfig()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (cfg) => {
          this.llmForm.patchValue(
            {
              provider: cfg.provider,
              model: cfg.model,
              baseUrl: cfg.base_url,
              credentialsPath: cfg.credentials_path,
              gcpProject: cfg.gcp_project,
              gcpLocation: cfg.gcp_location,
            },
            { emitEvent: false },
          );
        },
        error: () => { /* no saved config — form stays at defaults */ },
      });

    this.settingsSvc.getMigrationConfig()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (cfg) => {
          this.migrationForm.patchValue(
            {
              batchSize: cfg.batch_size,
              spotCheckSampleSize: cfg.spot_check_sample_size,
              shardCount: cfg.migration_shard_count,
            },
            { emitEvent: false },
          );
        },
        error: () => { /* no saved config — form stays at defaults */ },
      });

    // Reset test state whenever the user actually edits the form.
    // Using valueChanges (not blur) avoids false resets when focus simply moves
    // between fields within the form.
    this.sqlForm.valueChanges
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe(() => {
        if (
          (this.sqlTestState() === 'success' || this.sqlTestState() === 'saved') &&
          this._lastVerifiedValues !== null
        ) {
          const current = JSON.stringify(this.sqlForm.getRawValue());
          if (current !== this._lastVerifiedValues) {
            this.sqlTestState.set('idle');
            this.sqlTestMsg.set('');
          }
        }
      });
  }

  onSqlBlur(): void {
    if (this.sqlForm.invalid) return;
    this.settingsSvc.saveSqlServer(this.sqlForm.getRawValue())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ next: () => this._markSaved('sqlserver') });
    // NOTE: test state is no longer reset here — valueChanges handles that.
  }

  onEsBlur(): void {
    if (this.esForm.invalid) return;
    this.settingsSvc.saveElasticsearch(this.esForm.getRawValue())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ next: () => this._markSaved('elasticsearch') });
    this.esTestState.set('idle');
  }

  setDestination(value: string): void { this.destSvc.set(value); }

  onPgBlur(): void {
    if (this.pgForm.invalid) return;
    this.settingsSvc.savePgConfig(this.pgForm.getRawValue())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ next: () => this._markSaved('postgresql') });
    this.pgTestState.set('idle');
  }

  testPgConnection(): void {
    if (this.pgForm.invalid) return;
    this.pgTestState.set('testing');
    this.settingsSvc.savePgConfig(this.pgForm.getRawValue())
      .pipe(switchMap(() => this.settingsSvc.testPgConnection()), takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (r) => {
          const missing = (r.missing_extensions ?? []).join(', ');
          this.pgTestState.set(r.success && r.version_ok ? 'success' : 'error');
          this.pgTestMsg.set(
            !r.success ? (r.error ?? 'Connection failed')
              : `PostgreSQL ${r.version}` + (r.version_ok ? '' : ' — 18.x required') + (missing ? ` — missing extensions: ${missing}` : ' — extensions OK'),
          );
        },
        error: () => { this.pgTestState.set('error'); this.pgTestMsg.set('Connection failed'); },
      });
  }

  onLlmBlur(): void {
    this.settingsSvc.saveLlm(this.llmForm.getRawValue())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ next: () => this._markSaved('llm') });
  }

  onMigrationBlur(): void {
    if (this.migrationForm.invalid) return;
    this.settingsSvc.saveMigration(this.migrationForm.getRawValue())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ next: () => this._markSaved('migration') });
  }

  testSqlConnection(): void {
    if (this.sqlForm.invalid) return;
    this.sqlTestState.set('testing');
    this.settingsSvc.saveSqlServer(this.sqlForm.getRawValue())
      .pipe(
        switchMap(() => this.settingsSvc.testConnection('sqlserver')),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (r) => {
          this.sqlTestState.set(r.success ? 'success' : 'error');
          this.sqlTestMsg.set(r.message);
          if (r.success) {
            // Snapshot current values so we can detect future edits.
            this._lastVerifiedValues = JSON.stringify(this.sqlForm.getRawValue());
          }
        },
        error: () => { this.sqlTestState.set('error'); this.sqlTestMsg.set('Connection failed'); },
      });
  }

  testEsConnection(): void {
    if (this.esForm.invalid) return;
    this.esTestState.set('testing');
    this.settingsSvc.saveElasticsearch(this.esForm.getRawValue())
      .pipe(
        switchMap(() => this.settingsSvc.testConnection('elasticsearch')),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (r) => { this.esTestState.set(r.success ? 'success' : 'error'); this.esTestMsg.set(r.message); },
        error: ()  => { this.esTestState.set('error'); this.esTestMsg.set('Connection failed'); },
      });
  }

  /** Everything required before a migration may be created: a name, a tested source, a filled-in destination. */
  canReview(): boolean {
    this.formsTick(); // forms are not signals; this makes the zoneless view re-evaluate when they change
    const destOk = this.destination() === 'postgresql' ? this.pgForm.valid : this.esForm.valid;
    // 'success' only: a stored-but-never-tested source must be tested before a migration can be confirmed.
    return this.migrationName.value.trim().length > 0 && this.sqlTestState() === 'success' && destOk;
  }

  /** Step 1: nothing is created yet — just show the user what they are about to start. */
  reviewAndStart(): void {
    if (!this.canReview()) return;
    this.analysisError.set(null);
    this.confirmOpen.set(true);
  }

  /** The settings the user reviewed, without any secrets (passwords / API keys are never copied). */
  private _snapshot() {
    const sql = this.sqlForm.getRawValue();
    const dest = this.destination() === 'postgresql'
      ? (({ host, port, database, schemaName, username }) => ({ engine: 'PostgreSQL', host, port, database, schema: schemaName, username }))(this.pgForm.getRawValue())
      : (({ host, port, indexPrefix, username }) => ({ engine: 'Elasticsearch', host, port, index_prefix: indexPrefix, username }))(this.esForm.getRawValue());
    const llm = this.llmForm.getRawValue();
    const ci = this._buildCodeInsightConfig();
    return {
      source: { engine: 'SQL Server', host: sql.host, port: sql.port, database: sql.database, username: sql.username },
      destination: dest,
      llm: { provider: llm.provider, model: llm.model, base_url: llm.baseUrl, gcp_project: llm.gcpProject, gcp_location: llm.gcpLocation },
      migration: (({ batchSize, spotCheckSampleSize, shardCount }) => ({
        batch_size: batchSize, spot_check_sample_size: spotCheckSampleSize, shard_count: shardCount,
      }))(this.migrationForm.getRawValue()),
      code_insight: { repo_path: ci.repo_path, file_types: ci.file_types },
    };
  }

  /** Step 2: the user confirmed — only now is the project created and the analysis started. */
  confirmAndStart(): void {
    if (!this.canReview() || this.starting()) return;
    this.starting.set(true);
    const existing = (this.route.snapshot.queryParams['project_id'] as string | undefined) ?? this.createdId;
    // createdId: if the analysis fails after the project exists, a retry reuses it instead of making a duplicate.
    const project$ = existing
      ? of({ id: existing })
      : this.settingsSvc.createProject({
          name: this.migrationName.value.trim(),
          source_engine: 'SQL Server',
          target_engine: this.destSvc.label(),
          config: this._snapshot(),
        }).pipe(tap((p) => (this.createdId = p.id)));
    project$
      .pipe(switchMap((p) => this.settingsSvc.startAnalysis(p.id, this.destSvc.label())), takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: ({ session_id }) => {
          // Clear any stale state from a previous session before setting the new one.
          this.dashboardSvc.resetSession();
          this.pipelineSvc.setStage('CONNECT');
          this.socket.joinRoom(`session:${session_id}`);
          this.dashboardSvc.sessionId.set(session_id);
          this.router.navigate(['/dashboard']);
        },
        error: (err) => {
          const detail = err?.error?.detail ?? err?.message ?? 'Failed to start analysis. Check SQL Server connection and try again.';
          this.analysisError.set(typeof detail === 'string' ? detail : 'Failed to start the migration.');
          this.starting.set(false);
          this.confirmOpen.set(false);
        },
      });
  }

  toggleApiKey(): void {
    this.showApiKey.update((v) => !v);
  }

  llmModelPlaceholder(): string {
    switch (this.llmForm.value.provider) {
      case 'llama_cpp': return 'Leave blank to use qwen3-4b';
      case 'vertex_ai': return 'Leave blank to use gemini-2.0-flash-001';
      default:          return 'Leave blank to use provider default';
    }
  }

  onCodeInsightBlur(): void {
    this.settingsSvc.saveCodeInsight(this._buildCodeInsightConfig())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ next: () => this._markSaved('code_insight') });
  }

  testScan(): void {
    const cfg = this._buildCodeInsightConfig();
    if (!cfg.repo_path.trim()) return;
    this.scanState.set('scanning');
    this.scanMsg.set('');
    this.settingsSvc.testScan(cfg)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (r) => {
          if (r.valid) {
            this.scanState.set('success');
            this.scanMsg.set(`found ${r.cs_count.toLocaleString()} .cs and ${r.edmx_count.toLocaleString()} .edmx files`);
          } else {
            this.scanState.set('error');
            this.scanMsg.set(r.error ?? 'Scan failed');
          }
        },
        error: () => { this.scanState.set('error'); this.scanMsg.set('Scan failed'); },
      });
  }

  private _buildCodeInsightConfig(): CodeInsightConfig {
    const v = this.codeInsightForm.getRawValue();
    const fileTypes: string[] = [];
    if (v.scanCs)   fileTypes.push('.cs');
    if (v.scanEdmx) fileTypes.push('.edmx');
    // No repo path = a database-only migration: skip code analysis instead of waiting on a repo that isn't there.
    return { repo_path: v.repoPath, file_types: fileTypes, enabled: v.repoPath.trim().length > 0 };
  }

  private _markSaved(section: SavedSection): void {
    this.savedSection.set(section);
    setTimeout(() => this.savedSection.set(null), 1500);
  }
}
