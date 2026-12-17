import { CUSTOM_ELEMENTS_SCHEMA, signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ActivatedRoute, Router } from '@angular/router';
import { of } from 'rxjs';
import { describe, it, expect, vi } from 'vitest';

import { CommandCenterComponent } from './command-center.component';
import { DashboardService } from '../dashboard/dashboard.service';
import { PipelineService } from '../../core/services/pipeline.service';
import { ResolutionDeskService } from '../resolution-desk/services/resolution-desk.service';
import { CodeInsightService } from '../code-insight/code-insight.service';
import { JoinValidationService } from '../code-insight/join-validation.service';
import type { PipelineStage } from '../../shared/models/pipeline-state.model';

describe('CommandCenterComponent — auto-navigate on COMPLETE', () => {
  let fixture: ComponentFixture<CommandCenterComponent>;
  let currentStage: ReturnType<typeof signal<PipelineStage>>;
  let navigateSpy: ReturnType<typeof vi.fn>;

  function setup(initialStage: PipelineStage = 'MIGRATE') {
    currentStage = signal<PipelineStage>(initialStage);
    navigateSpy = vi.fn();

    TestBed.configureTestingModule({
      imports: [CommandCenterComponent],
      schemas: [CUSTOM_ELEMENTS_SCHEMA],
      providers: [
        // CommandCenterComponent's template uses RouterLink, which needs an ActivatedRoute
        // in the injector even though this test never navigates via it directly.
        { provide: ActivatedRoute, useValue: { snapshot: { queryParams: {} } } },
        {
          provide: DashboardService,
          useValue: {
            sessionId: signal<string | null>(null),
            erGraph: signal(null),
            tableStatuses: signal([]),
          },
        },
        {
          provide: PipelineService,
          useValue: {
            currentStage,
            getConfidenceScore: () => of({ sessionId: 'sess-1', confidenceScore: 0 }),
          },
        },
        {
          provide: ResolutionDeskService,
          useValue: { exceptions: signal([]), loadExceptions: vi.fn() },
        },
        { provide: CodeInsightService, useValue: { getRelationships: () => of({ data: [] }) } },
        {
          provide: JoinValidationService,
          useValue: { validations: signal([]), loadValidations: vi.fn() },
        },
        { provide: Router, useValue: { navigate: navigateSpy } },
      ],
    });

    // Strip the real child components (TableStatusGridComponent, ErDiagramComponent, etc.)
    // out of the template entirely — this test is only about the parent's own
    // navigate-on-COMPLETE effect, not the full child tree and everything it needs from
    // DashboardService. Standalone components carry their own schemas, so CUSTOM_ELEMENTS_SCHEMA
    // has to be set here (not just on the TestBed module) for the now-unknown child tags to no-op.
    TestBed.overrideComponent(CommandCenterComponent, {
      set: { imports: [], schemas: [CUSTOM_ELEMENTS_SCHEMA] },
    });

    fixture = TestBed.createComponent(CommandCenterComponent);
    fixture.detectChanges();
  }

  it('does not navigate while the pipeline is still running', () => {
    setup('MIGRATE');
    expect(navigateSpy).not.toHaveBeenCalled();
  });

  it('does not navigate for a stage other than COMPLETE', () => {
    setup('VALIDATE');
    expect(navigateSpy).not.toHaveBeenCalled();
  });

  it('navigates to /validation once the stage becomes COMPLETE', () => {
    setup('MIGRATE');
    currentStage.set('COMPLETE');
    fixture.detectChanges();
    expect(navigateSpy).toHaveBeenCalledWith(['/validation']);
  });

  it('does not navigate again on a redundant re-read of the same COMPLETE stage', () => {
    setup('MIGRATE');
    currentStage.set('COMPLETE');
    fixture.detectChanges();
    fixture.detectChanges();
    expect(navigateSpy).toHaveBeenCalledTimes(1);
  });
});
