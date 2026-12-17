import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Subject } from 'rxjs';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { environment } from '../../../environments/environment';
import { ReviewComponent } from './review.component';
import { ReviewSessionService } from './review-session.service';
import { SocketService } from '../../core/services/socket.service';

function buildSocketMock() {
  return {
    on: vi.fn(() => new Subject().asObservable()),
    isReconnecting: { set: vi.fn() },
    resync$: new Subject().asObservable(),
    connect: vi.fn(),
  };
}

const MAPPING_RESPONSE = {
  data: [
    {
      id: 'v1',
      mapping_id: 'mapping-1',
      session_id: 'sess-1',
      version_number: 1,
      content: {
        reasoning: 'Embed order_items as a nested array.',
        confidence: 'high',
        mapping: { properties: { order_id: { type: 'keyword' } } },
      },
      diff_from_previous: null,
      status: 'pending_review',
      feedback: null,
      created_at: '2026-06-11T00:00:00Z',
    },
    {
      id: 'v2',
      mapping_id: 'mapping-2',
      session_id: 'sess-1',
      version_number: 1,
      content: {
        reasoning: 'Separate index for customers.',
        confidence: 'medium',
        mapping: { properties: { customer_id: { type: 'keyword' } } },
      },
      diff_from_previous: null,
      status: 'approved',
      feedback: null,
      created_at: '2026-06-11T00:00:00Z',
    },
  ],
};

describe('ReviewComponent', () => {
  let fixture: ComponentFixture<ReviewComponent>;
  let httpMock: HttpTestingController;
  let reviewSession: ReviewSessionService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ReviewComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useFactory: buildSocketMock },
      ],
    }).compileComponents();

    fixture = TestBed.createComponent(ReviewComponent);
    httpMock = TestBed.inject(HttpTestingController);
    reviewSession = TestBed.inject(ReviewSessionService);
  });

  afterEach(() => {
    httpMock.verify();
  });

  it('should create', () => {
    fixture.detectChanges();
    expect(fixture.componentInstance).toBeTruthy();
  });

  it('loads mappings once a session ID is available and renders one card per mapping', () => {
    fixture.detectChanges();
    reviewSession.setSessionId('sess-1');
    fixture.detectChanges();

    httpMock
      .expectOne((r) => r.url === `${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    const req = httpMock.expectOne(
      (r) => r.url === `${environment.apiUrl}/api/mappings` && r.params.get('session_id') === 'sess-1',
    );
    req.flush(MAPPING_RESPONSE);
    fixture.detectChanges();

    const cards = fixture.nativeElement.querySelectorAll('app-mapping-card');
    expect(cards.length).toBe(2);
  });

  it('shows pending and approved counts', () => {
    fixture.detectChanges();
    reviewSession.setSessionId('sess-1');
    fixture.detectChanges();

    httpMock
      .expectOne((r) => r.url === `${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne((r) => r.url === `${environment.apiUrl}/api/mappings`).flush(MAPPING_RESPONSE);
    fixture.detectChanges();

    expect(fixture.componentInstance.pendingCount()).toBe(1);
    expect(fixture.componentInstance.approvedCount()).toBe(1);
  });

  it('calls the approve endpoint when a card emits approve', () => {
    fixture.detectChanges();
    reviewSession.setSessionId('sess-1');
    fixture.detectChanges();
    httpMock
      .expectOne((r) => r.url === `${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne((r) => r.url === `${environment.apiUrl}/api/mappings`).flush(MAPPING_RESPONSE);
    fixture.detectChanges();

    fixture.componentInstance.onApprove('mapping-1');

    const req = httpMock.expectOne(`${environment.apiUrl}/api/mappings/mapping-1/approve`);
    expect(req.request.body).toEqual({ session_id: 'sess-1' });
    req.flush({ data: { status: 'ok' } });
  });

  it('calls the feedback endpoint when a card emits submitFeedback', () => {
    fixture.detectChanges();
    reviewSession.setSessionId('sess-1');
    fixture.detectChanges();
    httpMock
      .expectOne((r) => r.url === `${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne((r) => r.url === `${environment.apiUrl}/api/mappings`).flush(MAPPING_RESPONSE);
    fixture.detectChanges();

    fixture.componentInstance.onSubmitFeedback('mapping-1', 'Use a nested object');

    const req = httpMock.expectOne(`${environment.apiUrl}/api/mappings/mapping-1/feedback`);
    expect(req.request.body).toEqual({ session_id: 'sess-1', feedback: 'Use a nested object' });
    req.flush({ data: {} }, { status: 202, statusText: 'Accepted' });
  });

  it('calls approve-all and reloads mappings', () => {
    fixture.detectChanges();
    reviewSession.setSessionId('sess-1');
    fixture.detectChanges();
    httpMock
      .expectOne((r) => r.url === `${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne((r) => r.url === `${environment.apiUrl}/api/mappings`).flush(MAPPING_RESPONSE);
    fixture.detectChanges();

    fixture.componentInstance.confirmApproveAll();

    const req = httpMock.expectOne(`${environment.apiUrl}/api/mappings/approve-all`);
    expect(req.request.body).toEqual({ session_id: 'sess-1' });
    req.flush({ data: { status: 'ok', approved_mapping_ids: [] } });

    httpMock
      .expectOne((r) => r.url === `${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne((r) => r.url === `${environment.apiUrl}/api/mappings`).flush(MAPPING_RESPONSE);
  });

  it('shows the approve-all confirmation modal listing pending mapping names', () => {
    fixture.detectChanges();
    reviewSession.setSessionId('sess-1');
    fixture.detectChanges();
    httpMock
      .expectOne((r) => r.url === `${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne((r) => r.url === `${environment.apiUrl}/api/mappings`).flush(MAPPING_RESPONSE);
    fixture.detectChanges();

    fixture.componentInstance.openApproveAllConfirm();
    fixture.detectChanges();

    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('[role="dialog"]')).toBeTruthy();
    expect(el.textContent).toContain('Mapping mapping-');
  });

  it('disables Approve All when a low-confidence mapping has not been acknowledged', () => {
    fixture.detectChanges();
    reviewSession.setSessionId('sess-1');
    fixture.detectChanges();
    httpMock
      .expectOne((r) => r.url === `${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne((r) => r.url === `${environment.apiUrl}/api/mappings`).flush({
      data: [{ ...MAPPING_RESPONSE.data[0], content: { ...MAPPING_RESPONSE.data[0].content, confidence: 'low' } }],
    });
    fixture.detectChanges();

    const btn: HTMLButtonElement = (fixture.nativeElement as HTMLElement).querySelector('.btn-primary')!;
    expect(btn.disabled).toBe(true);
  });
});
