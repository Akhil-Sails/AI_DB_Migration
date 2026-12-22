import { ChangeDetectionStrategy, Component, DestroyRef, computed, effect, inject, signal, OnInit } from '@angular/core';
import { DestinationService } from '../../core/services/destination.service';
import { RouterLink, Router, ActivatedRoute } from '@angular/router';
import { ActiveMigrationService } from '../../core/services/active-migration.service';
import { DashboardService } from '../dashboard/dashboard.service';
import { PipelineService } from '../../core/services/pipeline.service';
import { ResolutionDeskService } from '../resolution-desk/services/resolution-desk.service';
import { CodeInsightService } from '../code-insight/code-insight.service';
import { JoinValidationService } from '../code-insight/join-validation.service';
import { ImpliedRelationship } from '../er-diagram/er-diagram.service';

import { RunningStepComponent } from '../../shared/components/running-step/running-step.component';
import { PipelineStagesComponent } from '../dashboard/components/pipeline-stages/pipeline-stages.component';
import { TableStatusGridComponent } from '../dashboard/components/table-status-grid/table-status-grid.component';
import { AgentQuestionsComponent } from '../dashboard/components/agent-questions/agent-questions.component';
import { ErDiagramComponent } from '../er-diagram/er-diagram.component';
import { SessionLogComponent } from '../../layout/session-log.component';
import { PgMigrationPanelComponent } from '../portfolio/pg-migration-panel/pg-migration-panel.component';
import { ErrorsPanelComponent } from '../dashboard/components/errors-panel/errors-panel.component';
import { ProgressSummaryComponent } from '../dashboard/components/progress-summary/progress-summary.component';
import { SpinnerComponent } from '../../shared/components/spinner/spinner.component';
import { AggregateReviewPanelComponent } from '../aggregate-review/aggregate-review-panel.component';
import { JoinMismatchSectionComponent } from '../code-insight/components/join-mismatch-section/join-mismatch-section.component';

@Component({
  selector: 'app-command-center',
  templateUrl: './command-center.component.html',
  styleUrl: './command-center.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [
    RouterLink,
    PipelineStagesComponent, RunningStepComponent,
    TableStatusGridComponent,
    AgentQuestionsComponent,
    ErDiagramComponent,
    ErrorsPanelComponent,
    ProgressSummaryComponent,
    SpinnerComponent,
    AggregateReviewPanelComponent,
    JoinMismatchSectionComponent,
    PgMigrationPanelComponent,
    SessionLogComponent
  ]
})
export class CommandCenterComponent implements OnInit {
  readonly dest = inject(DestinationService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  readonly dashboardSvc = inject(DashboardService);
  readonly migration = inject(ActiveMigrationService);
  readonly pipelineSvc = inject(PipelineService);
  readonly resolutionDeskSvc = inject(ResolutionDeskService);
  readonly codeInsightSvc = inject(CodeInsightService);
  readonly joinValSvc = inject(JoinValidationService);

  readonly currentStage = this.pipelineSvc.currentStage;
  readonly sessionId = this.dashboardSvc.sessionId;
  readonly erGraph = this.dashboardSvc.erGraph;

  // ER Diagram is reference material, opened on demand rather than always on screen.
  readonly erModalOpen = signal(false);

  readonly confidenceScore = signal<number>(0); // Now dynamically fetched
  readonly confidenceTier = computed<'high' | 'mid' | 'low'>(() => {
    const score = this.confidenceScore();
    if (score > 85) return 'high';
    if (score >= 65) return 'mid';
    return 'low';
  });
  // Excluded tables (PostgreSQL mapping) are a decision, not work left: count them apart from the total.
  readonly tablesExcluded = computed(() => this.dashboardSvc.tableStatuses().filter(t => t.status === 'excluded').length);
  readonly tablesTotal = computed(() => this.dashboardSvc.tableStatuses().length - this.tablesExcluded());
  readonly tablesMapped = computed(() => this.dashboardSvc.tableStatuses().filter(t => t.status === 'approved' || t.status === 'migrated').length);
  readonly tablesExceptions = computed(() => this.dashboardSvc.tableStatuses().filter(t => t.status === 'error' || t.status === 'flagged').length);

  readonly impliedEdges = signal<ImpliedRelationship[]>([]);
  readonly codeReferences = computed(() => this.impliedEdges().length);
  readonly filesScanned = signal<number>(0);

  // True only when code insight actually ran and produced findings.
  // When the repo path is not configured the node sets skipped=true and no
  // relationships or join validations are written, so both lists stay empty.
  readonly codeInsightRan = computed(() =>
    this.impliedEdges().length > 0 || this.joinValSvc.validations().length > 0
  );

  readonly pendingResolutions = computed(() => this.resolutionDeskSvc.exceptions().filter(e => e.state === 'open').length);

  // Stage decision task (Join Warnings / Relationship Questions / Aggregate Review) is
  // surfaced via a header action card rather than always-on real estate, since exactly
  // one is ever active at a time and only matters while that stage is current.
  readonly stageTaskTitle = computed<string | null>(() => {
    switch (this.currentStage()) {
      case 'CODE_INSIGHT_REVIEW':
        return 'Code Insight — Join Warnings';
      case 'CLARIFY':
        return this.sessionId() ? 'Relationship Questions' : null;
      case 'AGGREGATE_DISCOVERY':
      case 'AGGREGATE_REVIEW':
        return this.sessionId() ? 'Aggregate Discovery Review' : null;
      default:
        return null;
    }
  });

  readonly stageTaskModalOpen = signal(false);

  constructor() {
    effect(() => {
      const sid = this.sessionId();
      if (sid) {
        this.loadMetrics(sid);
        this.joinValSvc.loadValidations(sid);
      }
    });

    // Close the modal automatically if the pipeline moves past the stage it was showing.
    effect(() => {
      if (!this.stageTaskTitle()) this.stageTaskModalOpen.set(false);
    });

    // Once the pipeline reaches COMPLETE — whether validation passed or found issues, see
    // app/agents/nodes/validate.py — land on the validation/complete view instead of leaving
    // the dashboard sitting on its last MIGRATE/VALIDATE progress snapshot with no further
    // signal that anything happened.
    effect(() => {
      if (this.currentStage() === 'COMPLETE') {
        this.router.navigate(['/validation']);
      }
    });
  }

  ngOnInit() {
    // ?session_id=... in the URL overrides whatever's in localStorage — lets a specific
    // session be loaded directly (e.g. after a stale-localStorage mismatch) without going
    // through the browser console. Takes effect before loadExceptions() below so it sees
    // the right session.
    const sidParam = this.route.snapshot.queryParamMap.get('session_id');
    if (sidParam) {
      this.dashboardSvc.sessionId.set(sidParam);
    }

    // Load exceptions specifically if not already loading
    this.resolutionDeskSvc.loadExceptions();
  }

  loadMetrics(sessionId: string) {
    this.codeInsightSvc.getRelationships(sessionId).subscribe({
      next: (res) => {
        this.impliedEdges.set(res.data || []);
      }
    });

    this.pipelineSvc.getConfidenceScore(sessionId).subscribe({
      next: (res) => {
        this.confidenceScore.set(res.confidenceScore);
      }
    });
  }

  openErDiagram() {
    this.erModalOpen.set(true);
  }

  closeErDiagram() {
    this.erModalOpen.set(false);
  }

  openStageTaskModal() {
    this.stageTaskModalOpen.set(true);
  }

  closeStageTaskModal() {
    this.stageTaskModalOpen.set(false);
  }

  continueCodeInsight() {
    const sid = this.sessionId();
    if (!sid) return;
    this.codeInsightSvc.continueReview(sid).subscribe();
  }

  goToResolutionDesk() {
    this.router.navigate(['/resolution-desk']);
  }
}
