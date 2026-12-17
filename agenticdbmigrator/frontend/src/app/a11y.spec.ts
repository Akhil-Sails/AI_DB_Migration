import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { ActivatedRoute, provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Subject, of } from 'rxjs';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { axe } from 'vitest-axe';

vi.mock('socket.io-client', () => ({
  io: vi.fn(() => ({
    on: vi.fn(),
    off: vi.fn(),
    emit: vi.fn(),
    disconnect: vi.fn(),
    connected: false,
  })),
}));

vi.mock('d3', () => {
  const sel = {
    attr: vi.fn().mockReturnThis(), append: vi.fn().mockReturnThis(),
    selectAll: vi.fn().mockReturnThis(), data: vi.fn().mockReturnThis(),
    join: vi.fn().mockReturnThis(), on: vi.fn().mockReturnThis(),
    call: vi.fn().mockReturnThis(), transition: vi.fn().mockReturnThis(),
    duration: vi.fn().mockReturnThis(), filter: vi.fn().mockReturnThis(),
    text: vi.fn().mockReturnThis(),
  };
  return {
    select: vi.fn(() => sel),
    forceSimulation: vi.fn(() => ({ force: vi.fn().mockReturnThis(), on: vi.fn().mockReturnThis(), stop: vi.fn() })),
    forceLink: vi.fn(() => ({ id: vi.fn().mockReturnThis(), distance: vi.fn().mockReturnThis() })),
    forceManyBody: vi.fn(() => ({ strength: vi.fn().mockReturnThis() })),
    forceCenter: vi.fn(),
    forceCollide: vi.fn(),
    zoom: vi.fn(() => ({ scaleExtent: vi.fn().mockReturnThis(), on: vi.fn().mockReturnThis(), transform: vi.fn() })),
    drag: vi.fn(() => ({ on: vi.fn().mockReturnThis() })),
    zoomTransform: vi.fn(() => ({ x: 0, y: 0, k: 1 })),
    zoomIdentity: { translate: vi.fn(() => ({ scale: vi.fn(() => ({})) })) },
  };
});

import { CommandCenterComponent } from './features/command-center/command-center.component';
import { ReviewComponent } from './features/review/review.component';
import { ReviewExpiredComponent } from './features/review/review-expired/review-expired.component';
import { ActionItemsComponent } from './features/action-items/action-items.component';
import { SettingsComponent } from './features/settings/settings.component';
import { ValidationReportComponent } from './features/validation/validation-report.component';
import { ValidationReportService } from './features/validation/validation-report.service';
import { DashboardService } from './features/dashboard/dashboard.service';
import { SocketService } from './core/services/socket.service';
import { ValidationReport } from './shared/models/validation-report.model';

function buildSocketMock() {
  return {
    on: vi.fn(() => new Subject().asObservable()),
    isReconnecting: { set: vi.fn() },
    resync$: new Subject().asObservable(),
    connect: vi.fn(),
  };
}

function makeReport(): ValidationReport {
  return {
    sessionId: 'sess-1',
    generatedAt: '2026-06-10T12:00:00Z',
    overallPass: true,
    totalIndexes: 1,
    indexesPassed: 1,
    indexesFailed: 0,
    totalRowsValidated: 3,
    spotCheckSampleSize: 50,
    results: [
      {
        indexName: 'migration_orders',
        sourceTables: ['orders', 'order_items'],
        sqlRowCount: 3,
        esDocCount: 3,
        countMatch: true,
        spotCheckTotal: 3,
        spotCheckPassed: 3,
        spotCheckFailed: 0,
        discrepancies: [],
      },
    ],
  };
}

async function expectNoViolations(fixture: ComponentFixture<unknown>): Promise<void> {
  fixture.detectChanges();
  const results = await axe(fixture.nativeElement);
  expect(results).toHaveNoViolations();
}

describe('Accessibility audit (axe-core)', () => {
  it('CommandCenterComponent has no critical/serious a11y violations', async () => {
    await TestBed.configureTestingModule({
      imports: [CommandCenterComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: SocketService, useFactory: buildSocketMock },
        { provide: ActivatedRoute, useValue: { queryParams: of({}) } }
      ],
    }).compileComponents();
    
    // Command Center requires D3/svg elements which may be tricky,
    // but the shell/cards should still be evaluatable.
    // Ensure the container is appended and sized for ErDiagram
    await expectNoViolations(TestBed.createComponent(CommandCenterComponent));
  });

  it('ReviewComponent has no critical/serious a11y violations', async () => {
    await TestBed.configureTestingModule({
      imports: [ReviewComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useFactory: buildSocketMock },
      ],
    }).compileComponents();

    await expectNoViolations(TestBed.createComponent(ReviewComponent));
  });

  it('ReviewExpiredComponent has no critical/serious a11y violations', async () => {
    await TestBed.configureTestingModule({
      imports: [ReviewExpiredComponent],
    }).compileComponents();

    await expectNoViolations(TestBed.createComponent(ReviewExpiredComponent));
  });

  it('ActionItemsComponent has no critical/serious a11y violations', async () => {
    await TestBed.configureTestingModule({
      imports: [ActionItemsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useFactory: buildSocketMock },
      ],
    }).compileComponents();

    await expectNoViolations(TestBed.createComponent(ActionItemsComponent));
  });

  it('SettingsComponent has no critical/serious a11y violations', async () => {
    await TestBed.configureTestingModule({
      imports: [SettingsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: SocketService, useFactory: buildSocketMock },
      ],
    }).compileComponents();

    await expectNoViolations(TestBed.createComponent(SettingsComponent));
  });

  it('ValidationReportComponent has no critical/serious a11y violations', async () => {
    const dashboardSvcStub = { sessionId: () => 'sess-1' };

    await TestBed.configureTestingModule({
      imports: [ValidationReportComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DashboardService, useValue: dashboardSvcStub },
      ],
    }).compileComponents();

    const svc = TestBed.inject(ValidationReportService);
    vi.spyOn(svc, 'getReport').mockReturnValue(of(makeReport()));

    await expectNoViolations(TestBed.createComponent(ValidationReportComponent));
  });
});
