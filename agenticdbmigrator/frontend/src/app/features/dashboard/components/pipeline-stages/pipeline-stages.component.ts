import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
  computed,
  effect,
} from '@angular/core';
import { PipelineService } from '../../../../core/services/pipeline.service';
import { PipelineStage } from '../../../../shared/models/pipeline-state.model';

const STAGES: PipelineStage[] = [
  'CONNECT', 'ANALYZE', 'CODE_INSIGHT', 'CLARIFY',
  'AGGREGATE_DISCOVERY', 'AGGREGATE_REVIEW',
  'PROPOSE', 'REVIEW', 'APPROVE', 'MIGRATE', 'VALIDATE', 'COMPLETE',
];

const STAGE_LABELS: Record<PipelineStage, string> = {
  CONNECT:              'Connect',
  ANALYZE:              'Analyze',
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

@Component({
  selector: 'app-pipeline-stages',
  templateUrl: './pipeline-stages.component.html',
  styleUrl: './pipeline-stages.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
})
export class PipelineStagesComponent {
  private pipelineSvc = inject(PipelineService);

  readonly stages = STAGES;
  readonly stageLabels = STAGE_LABELS;
  readonly currentStage = this.pipelineSvc.currentStage;

  readonly liveAnnouncement = signal('');

  readonly selectedSummaryStage = signal<PipelineStage | null>(null);
  readonly summarySheetOpen = signal(false);

  constructor() {
    effect(() => {
      const stage = this.currentStage();
      this.liveAnnouncement.set(`Pipeline advanced to ${STAGE_LABELS[stage]} stage.`);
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
    return STAGES.indexOf(normalized);
  });

  stageStatus(stage: PipelineStage): 'active' | 'completed' | 'pending' {
    const currentIdx = this.currentStageIndex();
    const stageIdx = STAGES.indexOf(stage);
    if (stageIdx === currentIdx) return 'active';
    if (stageIdx < currentIdx) return 'completed';
    return 'pending';
  }

  onStageClick(stage: PipelineStage): void {
    if (this.stageStatus(stage) !== 'completed') return;
    this.selectedSummaryStage.set(stage);
    this.summarySheetOpen.set(true);
  }

  closeSummarySheet(): void {
    this.summarySheetOpen.set(false);
    this.selectedSummaryStage.set(null);
  }
}
