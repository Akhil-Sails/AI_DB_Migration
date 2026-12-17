import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Subject } from 'rxjs';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { environment } from '../../../environments/environment';
import { ReviewService } from './review.service';
import { SocketService } from '../../core/services/socket.service';

const VERSION_CREATED = new Subject<{ mapping_id: string; version: number; diff_summary: unknown }>();

function buildSocketMock() {
  return {
    on: vi.fn(() => VERSION_CREATED.asObservable()),
    isReconnecting: { set: vi.fn() },
    resync$: new Subject().asObservable(),
    connect: vi.fn(),
  };
}

const MAPPING_V1 = {
  id: 'v1',
  mapping_id: 'mapping-1',
  session_id: 'sess-1',
  version_number: 1,
  content: { reasoning: 'first pass', confidence: 'medium', mapping: { properties: {} } },
  diff_from_previous: null,
  status: 'changes_requested',
  feedback: 'please revise',
  created_at: '2026-06-11T00:00:00Z',
};

const MAPPING_V2 = {
  ...MAPPING_V1,
  id: 'v2',
  version_number: 2,
  content: { reasoning: 'revised', confidence: 'high', mapping: { properties: {} } },
  diff_from_previous: { changed: { confidence: { from: 'medium', to: 'high' } } },
  status: 'pending_review',
  feedback: null,
};

describe('ReviewService', () => {
  let service: ReviewService;
  let httpMock: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useFactory: buildSocketMock },
      ],
    });
    service = TestBed.inject(ReviewService);
    httpMock = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    httpMock.verify();
  });

  it('loads mappings and computes pending/approved counts', () => {
    service.load('sess-1');
    httpMock
      .expectOne(`${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne(`${environment.apiUrl}/api/mappings?session_id=sess-1`).flush({
      data: [MAPPING_V1, { ...MAPPING_V1, mapping_id: 'mapping-2', status: 'approved' }],
    });

    expect(service.mappings().length).toBe(2);
    expect(service.pendingCount()).toBe(1);
    expect(service.approvedCount()).toBe(1);
  });

  it('updates a mapping and clears its waiting flag when a new version arrives via Socket.IO', () => {
    service.load('sess-1');
    httpMock
      .expectOne(`${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne(`${environment.apiUrl}/api/mappings?session_id=sess-1`).flush({ data: [MAPPING_V1] });

    service.waitingMappingIds.set(new Set(['mapping-1']));

    VERSION_CREATED.next({ mapping_id: 'mapping-1', version: 2, diff_summary: {} });

    httpMock.expectOne(`${environment.apiUrl}/api/mappings/mapping-1/versions`).flush({
      data: [MAPPING_V1, MAPPING_V2],
    });

    const updated = service.mappings()[0];
    expect(updated.versionNumber).toBe(2);
    expect(updated.status).toBe('pending_review');
    expect(updated.diffFromPrevious?.changed?.['confidence']).toEqual({ from: 'medium', to: 'high' });
    expect(service.waitingMappingIds().has('mapping-1')).toBe(false);
  });

  it('ignores version_created events for mappings not in the current list', () => {
    service.load('sess-1');
    httpMock
      .expectOne(`${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne(`${environment.apiUrl}/api/mappings?session_id=sess-1`).flush({ data: [MAPPING_V1] });

    VERSION_CREATED.next({ mapping_id: 'unknown-mapping', version: 2, diff_summary: {} });

    httpMock.expectNone(`${environment.apiUrl}/api/mappings/unknown-mapping/versions`);
  });

  it('marks a mapping approved after approveMapping resolves', () => {
    service.load('sess-1');
    httpMock
      .expectOne(`${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne(`${environment.apiUrl}/api/mappings?session_id=sess-1`).flush({ data: [MAPPING_V1] });

    service.approveMapping('mapping-1', 'sess-1').subscribe();
    httpMock.expectOne(`${environment.apiUrl}/api/mappings/mapping-1/approve`).flush({ data: { status: 'ok' } });

    expect(service.mappings()[0].status).toBe('approved');
  });

  it('updates mapping fields and refreshes the latest version', () => {
    service.load('sess-1');
    httpMock
      .expectOne(`${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne(`${environment.apiUrl}/api/mappings?session_id=sess-1`).flush({ data: [MAPPING_V1] });

    service.updateFields('mapping-1', 'sess-1', { order_id: { type: 'keyword' } }).subscribe();

    const req = httpMock.expectOne(`${environment.apiUrl}/api/mappings/mapping-1/fields`);
    expect(req.request.body).toEqual({ session_id: 'sess-1', properties: { order_id: { type: 'keyword' } } });
    req.flush({ data: { status: 'ok', mapping_id: 'mapping-1', version: 2, mapping_status: 'changes_requested' } });

    httpMock.expectOne(`${environment.apiUrl}/api/mappings/mapping-1/versions`).flush({ data: [MAPPING_V1, MAPPING_V2] });

    expect(service.mappings()[0].versionNumber).toBe(2);
  });

  it('marks a mapping rejected after rejectMapping resolves', () => {
    service.load('sess-1');
    httpMock
      .expectOne(`${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne(`${environment.apiUrl}/api/mappings?session_id=sess-1`).flush({ data: [MAPPING_V1] });

    service.rejectMapping('mapping-1', 'sess-1').subscribe();
    httpMock.expectOne(`${environment.apiUrl}/api/mappings/mapping-1/reject`).flush({ data: { status: 'ok' } });

    expect(service.mappings()[0].status).toBe('rejected');
    expect(service.rejectedCount()).toBe(1);
    expect(service.pendingCount()).toBe(0);
  });

  it('does not count rejected mappings as pending', () => {
    service.load('sess-1');
    httpMock
      .expectOne(`${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [], confirmed: [] } });
    httpMock.expectOne(`${environment.apiUrl}/api/mappings?session_id=sess-1`).flush({
      data: [
        { ...MAPPING_V1, status: 'rejected' },
        { ...MAPPING_V1, mapping_id: 'mapping-2', status: 'approved' },
      ],
    });

    expect(service.pendingCount()).toBe(0);
    expect(service.approvedCount()).toBe(1);
    expect(service.rejectedCount()).toBe(1);
  });

  it('computes canApproveAll based on low-confidence acknowledgement and open questions', () => {
    service.load('sess-1');
    httpMock
      .expectOne(`${environment.apiUrl}/api/clarify/questions?session_id=sess-1`)
      .flush({ data: { open: [{ id: 'q1' }], confirmed: [] } });
    httpMock.expectOne(`${environment.apiUrl}/api/mappings?session_id=sess-1`).flush({
      data: [{ ...MAPPING_V1, content: { ...MAPPING_V1.content, confidence: 'low' } }],
    });

    expect(service.allLowConfidenceAcknowledged()).toBe(false);
    expect(service.allQuestionsResolved()).toBe(false);
    expect(service.canApproveAll()).toBe(false);
  });
});
