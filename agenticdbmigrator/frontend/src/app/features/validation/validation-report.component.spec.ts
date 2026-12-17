import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { describe, it, expect, beforeEach, vi } from 'vitest';

import { ValidationReportComponent } from './validation-report.component';
import { ValidationReportService, MigrationSummary } from './validation-report.service';
import { DashboardService } from '../dashboard/dashboard.service';
import { IndexValidationResult, ValidationReport } from '../../shared/models/validation-report.model';

function makeSummary(overrides: Partial<MigrationSummary> = {}): MigrationSummary {
  return { tablesTotal: 3, tablesComplete: 3, rowsMigrated: 42, ...overrides };
}

function makeReport(overrides: Partial<ValidationReport> = {}): ValidationReport {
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
    ...overrides,
  };
}

describe('ValidationReportComponent', () => {
  let fixture: ComponentFixture<ValidationReportComponent>;
  let svc: ValidationReportService;

  function setup(
    reportResult = of(makeReport()),
    summaryResult = of(makeSummary()),
  ) {
    const dashboardSvcStub = { sessionId: () => 'sess-1' };

    TestBed.configureTestingModule({
      imports: [ValidationReportComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DashboardService, useValue: dashboardSvcStub },
      ],
    });

    svc = TestBed.inject(ValidationReportService);
    vi.spyOn(svc, 'getReport').mockReturnValue(reportResult);
    vi.spyOn(svc, 'getMigrationSummary').mockReturnValue(summaryResult);
    vi.spyOn(svc, 'exportReport').mockReturnValue(of(new Blob(['{}'], { type: 'application/json' })));
    vi.spyOn(svc, 'triggerDownload').mockImplementation(() => {});

    fixture = TestBed.createComponent(ValidationReportComponent);
    fixture.detectChanges();
  }

  it('should create and load the report', () => {
    setup();
    expect(fixture.componentInstance).toBeTruthy();
    expect(fixture.componentInstance.report()?.sessionId).toBe('sess-1');
  });

  it('should show overall pass badge when overallPass is true', () => {
    setup();
    const badge = fixture.nativeElement.querySelector('.vr__badge--pass');
    expect(badge?.textContent).toContain('All Passed');
  });

  it('should show failure summary and discrepancies when overallPass is false', () => {
    setup(
      of(
        makeReport({
          overallPass: false,
          indexesPassed: 0,
          indexesFailed: 1,
          results: [
            {
              indexName: 'migration_orders',
              sourceTables: ['orders'],
              sqlRowCount: 3,
              esDocCount: 2,
              countMatch: false,
              spotCheckTotal: 3,
              spotCheckPassed: 2,
              spotCheckFailed: 1,
              discrepancies: [{ pk: 3, field: 'total', sql_value: 20, es_value: 999 }],
            },
          ],
        }),
      ),
    );

    const summaryBadge = fixture.nativeElement.querySelector('.vr__summary .vr__badge--fail');
    expect(summaryBadge?.textContent).toContain('1 Failed');

    const itemHeader = fixture.nativeElement.querySelector('.vr__item-header');
    itemHeader.click();
    fixture.detectChanges();

    const discrepancy = fixture.nativeElement.querySelector('.vr__discrepancy');
    expect(discrepancy?.textContent).toContain('field=total');
  });

  it('should show an error message when no report exists', () => {
    setup(throwError(() => new Error('not found')));
    const empty = fixture.nativeElement.querySelector('.vr__empty');
    expect(empty?.textContent).toContain('No validation report available yet.');
  });

  it('onExport should call exportReport and triggerDownload', () => {
    setup();
    fixture.componentInstance.onExport('json');
    expect(svc.exportReport).toHaveBeenCalledWith('sess-1', 'json');
    expect(svc.triggerDownload).toHaveBeenCalled();
    const [, filename] = (svc.triggerDownload as any).mock.calls[0];
    expect(filename).toBe('validation-report-2026-06-10T12-00-00Z.json');
  });

  it('onExport pdf should use .pdf filename', () => {
    setup();
    fixture.componentInstance.onExport('pdf');
    expect(svc.exportReport).toHaveBeenCalledWith('sess-1', 'pdf');
    const [, filename] = (svc.triggerDownload as any).mock.calls[0];
    expect(filename).toBe('validation-report-2026-06-10T12-00-00Z.pdf');
  });

  it('shows the migration summary strip', () => {
    setup(of(makeReport()), of(makeSummary({ tablesTotal: 5, tablesComplete: 5, rowsMigrated: 100 })));
    const strip = fixture.nativeElement.querySelector('.vr__migration-summary');
    expect(strip?.textContent).toContain('5 of 5 tables complete');
    expect(strip?.textContent).toContain('100 rows migrated');
  });

  it('omits the summary strip when the summary request fails (best-effort)', () => {
    setup(of(makeReport()), throwError(() => new Error('boom')));
    expect(fixture.componentInstance.migrationSummary()).toBeNull();
    expect(fixture.nativeElement.querySelector('.vr__migration-summary')).toBeNull();
  });

  describe('failureReason', () => {
    function result(overrides: Partial<IndexValidationResult> = {}): IndexValidationResult {
      return {
        indexName: 'i',
        sourceTables: ['t'],
        sqlRowCount: 10,
        esDocCount: 10,
        countMatch: true,
        spotCheckTotal: 5,
        spotCheckPassed: 5,
        spotCheckFailed: 0,
        discrepancies: [],
        ...overrides,
      };
    }

    it('returns null for a passing result', () => {
      setup();
      expect(fixture.componentInstance.failureReason(result())).toBeNull();
    });

    it('identifies a document-id collision — every discrepancy shares the same pk', () => {
      setup();
      const r = result({
        countMatch: false,
        esDocCount: 1,
        discrepancies: [
          { pk: 'I9HT', field: 'a', sql_value: 1, es_value: 2 },
          { pk: 'I9HT', field: 'b', sql_value: 1, es_value: 2 },
        ],
      });
      expect(fixture.componentInstance.failureReason(r)).toContain('No unique primary key');
    });

    it('falls back to a generic row-count message when pks differ', () => {
      setup();
      const r = result({
        countMatch: false,
        esDocCount: 8,
        discrepancies: [
          { pk: 1, field: 'a', sql_value: 1, es_value: 2 },
          { pk: 2, field: 'b', sql_value: 1, es_value: 2 },
        ],
      });
      const reason = fixture.componentInstance.failureReason(r);
      expect(reason).toContain('Row count mismatch');
      expect(reason).toContain('10');
      expect(reason).toContain('8');
    });

    it('reports a field-value mismatch when counts match but spot-check failed', () => {
      setup();
      const r = result({ countMatch: true, spotCheckFailed: 1 });
      expect(fixture.componentInstance.failureReason(r)).toContain('Field values differ');
    });
  });
});
