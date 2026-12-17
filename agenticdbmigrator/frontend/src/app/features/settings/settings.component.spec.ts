import { TestBed, ComponentFixture } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting, HttpTestingController } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { Subject } from 'rxjs';
import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';
import { SettingsComponent } from './settings.component';
import { PipelineService } from '../../core/services/pipeline.service';
import { SocketService } from '../../core/services/socket.service';

function buildSocketMock() {
  return {
    on: vi.fn(() => new Subject().asObservable()),
    isReconnecting: { set: vi.fn() },
    resync$: new Subject().asObservable(),
    connect: vi.fn(),
  };
}

describe('SettingsComponent', () => {
  let fixture: ComponentFixture<SettingsComponent>;
  let component: SettingsComponent;
  let http: HttpTestingController;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [SettingsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: SocketService, useValue: buildSocketMock() },
      ],
    }).compileComponents();

    fixture = TestBed.createComponent(SettingsComponent);
    component = fixture.componentInstance;
    http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
    // Flush initial load requests
    http.match((req) => req.url.includes('/api/settings/code-insight')).forEach((req) => 
      req.flush({ data: { is_configured: false, file_types: [] } })
    );
    http.match((req) => req.url.includes('/api/connections')).forEach((req) => 
      req.flush({ data: { is_configured: false } })
    );
  });

  afterEach(() => {
    // Flush any pending auto-save requests
    http.match((req) => req.method === 'PUT').forEach((req) => req.flush({}));
    http.verify();
    TestBed.resetTestingModule();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  // ── Form validation ─────────────────────────────────────────

  it('should mark sqlForm invalid when host is empty', () => {
    component.sqlForm.controls.host.setValue('');
    expect(component.sqlForm.invalid).toBe(true);
  });

  it('should mark sqlForm valid when host and database are provided', () => {
    component.sqlForm.controls.host.setValue('db.example.com');
    component.sqlForm.controls.database.setValue('MyDB');
    expect(component.sqlForm.valid).toBe(true);
  });

  it('should mark esForm invalid when host is empty', () => {
    component.esForm.controls.host.setValue('');
    expect(component.esForm.invalid).toBe(true);
  });

  // ── Test connection states ──────────────────────────────────

  it('should transition sqlTestState from idle → testing on testSqlConnection()', () => {
    component.sqlForm.controls.host.setValue('db.example.com');
    component.sqlForm.controls.database.setValue('MyDB');
    component.testSqlConnection();
    expect(component.sqlTestState()).toBe('testing');
    http.expectOne((req) => req.url.includes('/api/connections/test')).flush({ data: { success: true, message: 'OK' } });
  });

  it('should set sqlTestState to success on successful test', () => {
    component.sqlForm.controls.host.setValue('db.example.com');
    component.sqlForm.controls.database.setValue('MyDB');
    component.testSqlConnection();
    http.expectOne((req) => req.url.includes('/api/connections/test')).flush({ data: { success: true, message: 'Connected' } });
    expect(component.sqlTestState()).toBe('success');
    expect(component.sqlTestMsg()).toBe('Connected');
  });

  it('should set sqlTestState to error when success=false', () => {
    component.sqlForm.controls.host.setValue('db.example.com');
    component.sqlForm.controls.database.setValue('MyDB');
    component.testSqlConnection();
    http.expectOne((req) => req.url.includes('/api/connections/test')).flush({ data: { success: false, message: 'Auth failed' } });
    expect(component.sqlTestState()).toBe('error');
  });

  it('should set esTestState to success on successful es test', () => {
    component.esForm.controls.host.setValue('es.example.com');
    component.testEsConnection();
    http.expectOne((req) => req.url.includes('/api/connections/test')).flush({ data: { success: true, message: 'ES 8.12' } });
    expect(component.esTestState()).toBe('success');
  });

  // ── Start Analysis button ───────────────────────────────────

  it('canStartAnalysis should be false initially', () => {
    expect(component.canStartAnalysis()).toBe(false);
  });

  it('canStartAnalysis should be false if only sql is green', () => {
    component.sqlTestState.set('success');
    expect(component.canStartAnalysis()).toBe(false);
  });

  it('canStartAnalysis should be true when both connections are green', () => {
    component.sqlTestState.set('success');
    component.esTestState.set('success');
    expect(component.canStartAnalysis()).toBe(true);
  });

  // ── API key visibility toggle ───────────────────────────────

  it('should start with API key hidden', () => {
    expect(component.showApiKey()).toBe(false);
  });

  it('should toggle API key visibility', () => {
    component.toggleApiKey();
    expect(component.showApiKey()).toBe(true);
    component.toggleApiKey();
    expect(component.showApiKey()).toBe(false);
  });

  it('should render API key input as password by default', () => {
    fixture.detectChanges();
    const input: HTMLInputElement = fixture.nativeElement.querySelector('#llm-key');
    expect(input.type).toBe('password');
  });

  it('should render API key input as text when shown', () => {
    component.showApiKey.set(true);
    fixture.detectChanges();
    const input: HTMLInputElement = fixture.nativeElement.querySelector('#llm-key');
    expect(input.type).toBe('text');
  });

  // ── Privacy notice ──────────────────────────────────────────

  it('should render privacy notice in DOM below API key', () => {
    const notice = fixture.nativeElement.querySelector('.privacy-notice');
    expect(notice).toBeTruthy();
    expect(notice.textContent).toContain('No row data or credentials are ever included');
  });

  // ── Mid-session banner ──────────────────────────────────────

  it('should not show mid-session banner when stage is CONNECT', () => {
    const pipeline = TestBed.inject(PipelineService);
    pipeline.setStage('CONNECT');
    fixture.detectChanges();
    const banner = fixture.nativeElement.querySelector('.banner-mid-session');
    expect(banner).toBeNull();
  });

  it('should show mid-session banner when stage is past CONNECT', () => {
    const pipeline = TestBed.inject(PipelineService);
    pipeline.setStage('ANALYZE');
    fixture.detectChanges();
    const banner = fixture.nativeElement.querySelector('.banner-mid-session');
    expect(banner).toBeTruthy();
  });

  // ── Saved badge ─────────────────────────────────────────────

  it('should show saved badge for sqlserver section when sql save succeeds', () => {
    vi.useFakeTimers();
    component.sqlForm.controls.host.setValue('db.example.com');
    component.sqlForm.controls.database.setValue('MyDB');
    component.onSqlBlur();
    http.expectOne((req) => req.url.includes('/api/connections/sqlserver')).flush(null);
    fixture.detectChanges();
    expect(component.savedSection()).toBe('sqlserver');
    vi.advanceTimersByTime(1500);
    expect(component.savedSection()).toBeNull();
    vi.useRealTimers();
  });
});
