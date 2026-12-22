import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
  computed,
  effect,
} from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../../../environments/environment';
import { PipelineService } from '../../../../core/services/pipeline.service';
import { DestinationService } from '../../../../core/services/destination.service';
import { PipelineStage } from '../../../../shared/models/pipeline-state.model';

const STAGES: PipelineStage[] = [
  'CONNECT', 'ANALYZE', 'CODE_INSIGHT', 'CLARIFY',
  'AGGREGATE_DISCOVERY', 'AGGREGATE_REVIEW',
  'PROPOSE', 'REVIEW', 'APPROVE', 'MIGRATE', 'VALIDATE', 'COMPLETE',
];

// PostgreSQL copies table to table: no Code Insight / Clarify / aggregate stages.
const PG_STAGES: PipelineStage[] = ['CONNECT', 'ANALYZE', 'COMPARE', 'MAP', 'REVIEW', 'APPROVE', 'MIGRATE', 'VALIDATE', 'COMPLETE'];

const STAGE_LABELS: Record<PipelineStage, string> = {
  CONNECT:              'Connect',
  ANALYZE:              'Analyze',
  COMPARE:              'Compare',
  MAP:                  'Map',
  CODE_INSIGHT:           'Code Insight',
  CODE_INSIGHT_REVIEW:    'Code Insight',
  CODE_INSIGHT_REVIEWED:  'Code Insight',
  CLARIFY:              'Clarify',
  AGGREGATE_DISCOVERY:  'Aggregate Discovery',
  AGGREGATE_REVIEW:     'Aggregate Review',
  AGGREGATE_REVIEWED:   'Aggregate Review',
  PROPOSE:              'Propose',
  REVIEW:               'Review',
  APPROVE:              'Approve',
  MIGRATE:              'Migrate',
  VALIDATE:             'Validate',
  COMPLETE:             'Complete',
};

// Same wording as the tabs of the PostgreSQL panel (Connection, Compare schemas, Mapping review, Load data).
const PG_LABELS: Record<PipelineStage, string> = {
  ...STAGE_LABELS,
  ANALYZE: 'Read source',
  COMPARE: 'Compare schemas',
  MAP: 'Map tables',
  REVIEW: 'Review mapping',
  MIGRATE: 'Load data',
};

@Component({
  selector: 'app-pipeline-stages',
  templateUrl: './pipeline-stages.component.html',
  styleUrl: './pipeline-stages.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
})
export class PipelineStagesComponent {
  private pipelineSvc = inject(PipelineService);
  readonly destination = inject(DestinationService);

  private http = inject(HttpClient);
  // PostgreSQL keeps the Code Insight stage only when the settings name a repository.
  private readonly codeInsightOn = signal(false);
  readonly stages = computed(() => {
    if (this.destination.engine() !== 'postgresql') return STAGES;
    return this.codeInsightOn() ? PG_STAGES.flatMap((s) => (s === 'ANALYZE' ? [s, 'CODE_INSIGHT' as PipelineStage] : [s])) : PG_STAGES;
  });
  get stageLabels(): Record<PipelineStage, string> {
    return this.destination.engine() === 'postgresql' ? PG_LABELS : STAGE_LABELS;
  }
  readonly currentStage = this.pipelineSvc.currentStage;

  readonly liveAnnouncement = signal('');

  readonly selectedSummaryStage = signal<PipelineStage | null>(null);
  readonly summarySheetOpen = signal(false);

  constructor() {
    this.http.get<{ data: { repo_path: string; enabled: boolean } }>(`${environment.apiUrl}/api/settings/code-insight`).subscribe({
      next: (r) => this.codeInsightOn.set(!!r.data?.enabled && !!r.data?.repo_path?.trim()),
      error: () => this.codeInsightOn.set(false),
    });
    effect(() => {
      const stage = this.currentStage();
      this.liveAnnouncement.set(`Pipeline advanced to ${this.stageLabels[stage]} stage.`);
    });
  }

  // Backend-internal review sub-states map to their visible tracker stage.
  private _normalizeStage(stage: PipelineStage): PipelineStage {
    if (stage === 'AGGREGATE_REVIEWED') return 'AGGREGATE_REVIEW';
    if (stage === 'CODE_INSIGHT_REVIEW' || stage === 'CODE_INSIGHT_REVIEWED') return 'CODE_INSIGHT';
    return stage;
  }

  readonly currentStageIndex = computed(() => {
    const normalized = this._normalizeStage(this.currentStage());
    return this.stages().indexOf(normalized);
  });

  stageStatus(stage: PipelineStage): 'active' | 'completed' | 'pending' {
    const currentIdx = this.currentStageIndex();
    const stageIdx = this.stages().indexOf(stage);
    if (stageIdx === currentIdx) return 'active';
    if (stageIdx < currentIdx) return 'completed';
    return 'pending';
  }

  // Steps of a PostgreSQL migration and the panel tab each one is worked in.
  private static readonly PG_TAB: Partial<Record<PipelineStage, 'connection' | 'compare' | 'mapping' | 'load' | 'validate'>> = {
    CONNECT: 'connection', ANALYZE: 'connection', COMPARE: 'compare', MAP: 'mapping', REVIEW: 'mapping',
    APPROVE: 'mapping', MIGRATE: 'load', VALIDATE: 'validate', COMPLETE: 'validate',
  };

  canOpen(stage: PipelineStage): boolean {
    if (this.destination.engine() === 'postgresql') return this.stageStatus(stage) !== 'pending' && !!PipelineStagesComponent.PG_TAB[stage];
    return this.stageStatus(stage) === 'completed';
  }

  onStageClick(stage: PipelineStage): void {
    const tab = PipelineStagesComponent.PG_TAB[stage];
    if (this.destination.engine() === 'postgresql' && tab && this.canOpen(stage)) {
      this.pipelineSvc.pgTabRequest.update((r) => ({ tab, n: (r?.n ?? 0) + 1 }));
      return;
    }
    if (this.stageStatus(stage) !== 'completed') return;
    this.selectedSummaryStage.set(stage);
    this.summarySheetOpen.set(true);
  }

  closeSummarySheet(): void {
    this.summarySheetOpen.set(false);
    this.selectedSummaryStage.set(null);
  }
}
