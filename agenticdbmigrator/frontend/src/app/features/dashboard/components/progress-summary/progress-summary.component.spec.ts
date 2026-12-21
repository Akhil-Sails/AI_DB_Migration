import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { environment } from '../../../../../environments/environment';
import { PipelineService } from '../../../../core/services/pipeline.service';
import { SocketService } from '../../../../core/services/socket.service';
import { DashboardService } from '../../dashboard.service';
import { ProgressSummaryComponent } from './progress-summary.component';

describe('ProgressSummaryComponent', () => {
  let fixture: ComponentFixture<ProgressSummaryComponent>;
  let httpMock: HttpTestingController;
  let pipelineSvc: PipelineService;
  let dashboardSvc: DashboardService;
  let progressUpdated$: Subject<{ table_name: string; rows_migrated: number }>;
  let tableCompleted$: Subject<{ table_name: string }>;

  beforeEach(async () => {
    progressUpdated$ = new Subject();
    tableCompleted$ = new Subject();

    const mockSocket = {
      on: vi.fn((event: string) => {
        if (event === 'migration:progress_updated') return progressUpdated$.asObservable();
        if (event === 'migration:table_completed') return tableCompleted$.asObservable();
        return new Subject().asObservable();
      }),
      isReconnecting: { set: vi.fn() },
      resync$: new Subject().asObservable(),
      connect: vi.fn(),
      joinRoom: vi.fn(),
    };

    await TestBed.configureTestingModule({
      imports: [ProgressSummaryComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useValue: mockSocket },
      ],
    }).compileComponents();

    httpMock = TestBed.inject(HttpTestingController);
    pipelineSvc = TestBed.inject(PipelineService);
    dashboardSvc = TestBed.inject(DashboardService);
    dashboardSvc.sessionId.set('sess-1');

    fixture = TestBed.createComponent(ProgressSummaryComponent);
  });

  afterEach(() => {
    // DashboardService fires these on any session id; they are not what this spec tests.
    httpMock.match((r) => /\/api\/(schema\/er-diagram|pipeline\/state|migration\/risk-report)$/.test(r.url));
    httpMock.verify();
    TestBed.resetTestingModule();
  });

  function flushProgress(data: Partial<{
    is_running: boolean;
    is_paused: boolean;
    tables_total: number;
    tables_complete: number;
    rows_migrated: number;
    tables: { table_name: string; rows_completed: number }[];
  }> = {}): void {
    const req = httpMock.expectOne(
      (r) => r.url === `${environment.apiUrl}/api/migration/progress`,
    );
    req.flush({
      data: {
        is_running: true,
        is_paused: false,
        tables_total: 2,
        tables_complete: 0,
        rows_migrated: 0,
        tables: [],
        ...data,
      },
    });
  }

  it('is hidden when not in MIGRATE or VALIDATE stage', () => {
    pipelineSvc.setStage('REVIEW');
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('.progress-summary')).toBeFalsy();
  });

  it('is visible during MIGRATE and loads progress', () => {
    pipelineSvc.setStage('MIGRATE');
    fixture.detectChanges();

    flushProgress({
      tables_total: 5,
      tables_complete: 2,
      rows_migrated: 100,
      tables: [{ table_name: 'orders', rows_completed: 100 }],
    });
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('.progress-summary')).toBeTruthy();
    expect(fixture.componentInstance.tablesTotal()).toBe(5);
    expect(fixture.componentInstance.tablesComplete()).toBe(2);
    expect(fixture.componentInstance.rowsMigrated()).toBe(100);
  });

  it('remains visible during VALIDATE', () => {
    pipelineSvc.setStage('VALIDATE');
    fixture.detectChanges();
    flushProgress();
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('.progress-summary')).toBeTruthy();
  });

  it('updates rowsMigrated from migration:progress_updated events', () => {
    pipelineSvc.setStage('MIGRATE');
    fixture.detectChanges();
    flushProgress();
    fixture.detectChanges();

    progressUpdated$.next({ table_name: 'orders', rows_migrated: 42 });

    expect(fixture.componentInstance.rowsMigrated()).toBe(42);
  });

  it('increments tablesComplete on migration:table_completed events', () => {
    pipelineSvc.setStage('MIGRATE');
    fixture.detectChanges();
    flushProgress({ tables_total: 2, tables_complete: 0 });
    fixture.detectChanges();

    tableCompleted$.next({ table_name: 'orders' });

    expect(fixture.componentInstance.tablesComplete()).toBe(1);
  });

  it('opens the pause popover and confirms pause', () => {
    pipelineSvc.setStage('MIGRATE');
    fixture.detectChanges();
    flushProgress();
    fixture.detectChanges();

    fixture.componentInstance.togglePausePopover();
    fixture.detectChanges();
    expect(fixture.componentInstance.pausePopoverOpen()).toBe(true);

    fixture.componentInstance.confirmPause();
    const req = httpMock.expectOne(`${environment.apiUrl}/api/migration/pause`);
    expect(req.request.body).toEqual({ session_id: 'sess-1' });
    req.flush({ data: { status: 'pausing' } });

    expect(fixture.componentInstance.isPaused()).toBe(true);
    expect(fixture.componentInstance.pausePopoverOpen()).toBe(false);
  });

  it.each([['pause'], ['stop']])('%s with nothing running (409) closes the dialog, says why and resyncs to Resume', (kind) => {
    pipelineSvc.setStage('MIGRATE');
    fixture.detectChanges();
    flushProgress(); // the panel believes it is running
    fixture.detectChanges();

    if (kind === 'pause') { fixture.componentInstance.togglePausePopover(); fixture.componentInstance.confirmPause(); }
    else { fixture.componentInstance.openStopModal(); fixture.componentInstance.confirmStop(); }
    httpMock.expectOne(`${environment.apiUrl}/api/migration/pause`)
      .flush({ detail: 'No migration in progress' }, { status: 409, statusText: 'Conflict' });
    flushProgress({ is_running: false, tables: [{ table_name: 'orders', rows_completed: 5 }] }); // idle, with work already done
    fixture.detectChanges();

    expect(fixture.componentInstance.pausePopoverOpen()).toBe(false);
    expect(fixture.componentInstance.stopModalOpen()).toBe(false);
    expect(fixture.componentInstance.actionError()).toContain('Nothing is running');
    expect(fixture.nativeElement.textContent).toContain('Resume Migration');
  });

  it('shows Resume when paused', () => {
    pipelineSvc.setStage('MIGRATE');
    fixture.detectChanges();
    flushProgress({ is_paused: true });
    fixture.detectChanges();

    expect(fixture.componentInstance.isPaused()).toBe(true);
    const resumeBtn = Array.from(fixture.nativeElement.querySelectorAll('button')).find(
      (b) => (b as HTMLElement).textContent?.trim() === 'Resume Migration',
    );
    expect(resumeBtn).toBeTruthy();
  });

  it('opens the stop modal and "Keep Running" closes it without an API call', () => {
    pipelineSvc.setStage('MIGRATE');
    fixture.detectChanges();
    flushProgress();
    fixture.detectChanges();

    fixture.componentInstance.openStopModal();
    fixture.detectChanges();
    expect(fixture.componentInstance.stopModalOpen()).toBe(true);

    fixture.componentInstance.keepRunning();
    fixture.detectChanges();
    expect(fixture.componentInstance.stopModalOpen()).toBe(false);
  });

  it('"Stop Migration" calls pause and marks as paused', () => {
    pipelineSvc.setStage('MIGRATE');
    fixture.detectChanges();
    flushProgress();
    fixture.detectChanges();

    fixture.componentInstance.openStopModal();
    fixture.componentInstance.confirmStop();

    const req = httpMock.expectOne(`${environment.apiUrl}/api/migration/pause`);
    req.flush({ data: { status: 'pausing' } });

    expect(fixture.componentInstance.isPaused()).toBe(true);
    expect(fixture.componentInstance.stopModalOpen()).toBe(false);
  });
});
