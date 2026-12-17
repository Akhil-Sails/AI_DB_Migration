import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';

import { ErrorsPanelComponent } from './errors-panel.component';
import { ErrorService } from '../../../../core/services/error.service';
import { DashboardService } from '../../dashboard.service';
import { environment } from '../../../../../environments/environment';
import { ErrorResponse } from '../../../../shared/models/error.model';

function makeError(overrides: Partial<ErrorResponse> = {}): ErrorResponse {
  return {
    id: 'e1',
    code: 'MIGRATION_FAILED',
    message: 'Migration failed: boom',
    stage: 'MIGRATE',
    actionableFor: 'developer',
    retryable: true,
    technicalDetails: 'RuntimeError: boom',
    timestamp: '2026-06-12T00:00:00Z',
    ...overrides,
  };
}

describe('ErrorsPanelComponent', () => {
  let fixture: ComponentFixture<ErrorsPanelComponent>;
  let httpMock: HttpTestingController;
  let errorSvc: ErrorService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ErrorsPanelComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ErrorService, useValue: { errors: () => [] as ErrorResponse[], load: vi.fn(), dismissError: vi.fn() } },
      ],
    }).compileComponents();

    fixture = TestBed.createComponent(ErrorsPanelComponent);
    errorSvc = TestBed.inject(ErrorService);
    httpMock = TestBed.inject(HttpTestingController);

    const dashSvc = TestBed.inject(DashboardService);
    dashSvc.sessionId.set('sess-1');
  });

  afterEach(() => {
    httpMock.verify();
  });

  it('should create', () => {
    fixture.detectChanges();
    expect(fixture.componentInstance).toBeTruthy();
  });

  it('should show empty state when there are no errors', () => {
    fixture.detectChanges();
    const empty = fixture.nativeElement.querySelector('[role="status"]');
    expect(empty).toBeTruthy();
    expect(empty.textContent).toContain('No errors.');
  });

  it('should load errors for the current session on init', () => {
    fixture.detectChanges();
    expect(errorSvc.load).toHaveBeenCalledWith('sess-1', 'developer');
  });

  it('should render an error card with a slide-in item', () => {
    vi.spyOn(errorSvc, 'errors').mockReturnValue([makeError()]);
    fixture.detectChanges();

    const item = fixture.nativeElement.querySelector('.ep__item');
    expect(item).toBeTruthy();
    expect(item.textContent).toContain('Migration failed: boom');
  });

  it('should show technical details for developer role', () => {
    vi.spyOn(errorSvc, 'errors').mockReturnValue([makeError()]);
    fixture.detectChanges();

    const details = fixture.nativeElement.querySelector('details');
    expect(details).toBeTruthy();
    expect(details.textContent).toContain('RuntimeError: boom');
  });

  it('should hide technical details for tech lead role', () => {
    vi.spyOn(errorSvc, 'errors').mockReturnValue([makeError()]);
    fixture.detectChanges();

    fixture.componentInstance.setRole('tech_lead');
    fixture.detectChanges();

    const details = fixture.nativeElement.querySelector('details');
    expect(details).toBeFalsy();
  });

  it('should sort errors by stage order then table name', () => {
    vi.spyOn(errorSvc, 'errors').mockReturnValue([
      makeError({ id: 'e1', stage: 'ANALYZE', tableName: 'orders' }),
      makeError({ id: 'e2', stage: 'MIGRATE', tableName: 'customers' }),
      makeError({ id: 'e3', stage: 'MIGRATE', tableName: 'audit_log' }),
    ]);
    fixture.detectChanges();

    const sorted = fixture.componentInstance.sortedErrors();
    expect(sorted.map((e) => e.id)).toEqual(['e3', 'e2', 'e1']);
  });

  it('should call retry endpoint and show spinner while retrying', () => {
    vi.spyOn(errorSvc, 'errors').mockReturnValue([
      makeError({ stage: 'MIGRATE', tableName: undefined }),
    ]);
    fixture.detectChanges();

    const retryBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.btn-primary');
    expect(retryBtn).toBeTruthy();
    retryBtn.click();
    fixture.detectChanges();

    expect(fixture.componentInstance.isRetrying('e1')).toBe(true);

    const req = httpMock.expectOne(`${environment.apiUrl}/api/migration/resume`);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ session_id: 'sess-1' });
    req.flush({ data: {} });

    expect(fixture.componentInstance.isRetrying('e1')).toBe(false);
  });

  it('should call dismissError when dismiss is clicked', () => {
    vi.spyOn(errorSvc, 'errors').mockReturnValue([makeError({ retryable: false })]);
    fixture.detectChanges();

    const dismissBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.btn-ghost');
    dismissBtn.click();

    expect(errorSvc.dismissError).toHaveBeenCalledWith('e1');
  });

  it('should not show a retry button for non-retryable errors', () => {
    vi.spyOn(errorSvc, 'errors').mockReturnValue([makeError({ retryable: false })]);
    fixture.detectChanges();

    const retryBtn = fixture.nativeElement.querySelector('.btn-primary');
    expect(retryBtn).toBeFalsy();
  });
});
