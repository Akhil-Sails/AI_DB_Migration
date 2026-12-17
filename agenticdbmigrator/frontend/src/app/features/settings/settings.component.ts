import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { ReactiveFormsModule, FormControl, FormGroup, Validators } from '@angular/forms';
import { Router, ActivatedRoute } from '@angular/router';
import { switchMap } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { SpinnerComponent } from '../../shared/components/spinner/spinner.component';
import { PipelineService } from '../../core/services/pipeline.service';
import { SettingsService, type CodeInsightConfig } from './settings.service';
import { SocketService } from '../../core/services/socket.service';
import { DashboardService } from '../dashboard/dashboard.service';

export type TestState = 'idle' | 'testing' | 'success' | 'saved' | 'error';
export type ScanState = 'idle' | 'scanning' | 'success' | 'error';
type SavedSection = 'sqlserver' | 'elasticsearch' | 'llm' | 'migration' | 'code_insight' | null;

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
  });

  readonly esForm = new FormGroup({
    host:        new FormControl('', { nonNullable: true, validators: Validators.required }),
    port:        new FormControl(9200, { nonNullable: true, validators: Validators.required }),
    indexPrefix: new FormControl('migration', { nonNullable: true }),
    username:    new FormControl('', { nonNullable: true }),
    password:    new FormControl('', { nonNullable: true }),
  });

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
              { host: cfg.host, port: cfg.port, database: cfg.database, username: cfg.username },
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

  startAnalysis(): void {
    if (!this.canStartAnalysis()) return;
    this.analysisError.set(null);
    const projectId = this.route.snapshot.queryParams['project_id'];
    this.settingsSvc.startAnalysis(projectId)
      .pipe(takeUntilDestroyed(this.destroyRef))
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
          this.analysisError.set(detail);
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
    return { repo_path: v.repoPath, file_types: fileTypes, enabled: true };
  }

  private _markSaved(section: SavedSection): void {
    this.savedSection.set(section);
    setTimeout(() => this.savedSection.set(null), 1500);
  }
}
