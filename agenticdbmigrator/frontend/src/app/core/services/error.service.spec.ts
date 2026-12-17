import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Subject } from 'rxjs';
import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';
import { environment } from '../../../environments/environment';
import { ErrorResponse } from '../../shared/models/error.model';
import { ErrorService } from './error.service';
import { SocketService } from './socket.service';

function makeError(overrides: Partial<ErrorResponse> = {}): ErrorResponse {
  return {
    id: crypto.randomUUID(),
    code: '500',
    message: 'Test error',
    timestamp: new Date().toISOString(),
    ...overrides,
  };
}

describe('ErrorService', () => {
  let service: ErrorService;
  let httpMock: HttpTestingController;
  let migrationError$: Subject<{ error: Record<string, unknown>; table_name: string; stage: string }>;

  beforeEach(() => {
    migrationError$ = new Subject();

    const mockSocket = {
      on: vi.fn((event: string) => {
        if (event === 'migration:error') return migrationError$.asObservable();
        return new Subject().asObservable();
      }),
    };

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useValue: mockSocket },
      ],
    });
    service = TestBed.inject(ErrorService);
    httpMock = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    httpMock.verify();
    TestBed.resetTestingModule();
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('should start with empty errors signal', () => {
    expect(service.errors()).toEqual([]);
  });

  it('should add error via handleError()', () => {
    const err = makeError({ message: 'Boom' });
    service.handleError(err);
    expect(service.errors()).toHaveLength(1);
    expect(service.errors()[0].message).toBe('Boom');
  });

  it('should clear errors by table name', () => {
    service.handleError(makeError({ tableName: 'orders' }));
    service.handleError(makeError({ tableName: 'customers' }));
    service.clearTableErrors('orders');
    expect(service.errors()).toHaveLength(1);
    expect(service.errors()[0].tableName).toBe('customers');
  });

  it('should receive errors from socket migration:error event', () => {
    migrationError$.next({
      error: { id: 'e1', code: 'MIGRATION_FAILED', message: 'socket error', actionable_for: 'developer' },
      table_name: 'orders',
      stage: 'MIGRATE',
    });
    expect(service.errors()).toHaveLength(1);
    expect(service.errors()[0].message).toBe('socket error');
    expect(service.errors()[0].tableName).toBe('orders');
    expect(service.errors()[0].actionableFor).toBe('developer');
  });

  it('should strip technical details that look like a stack trace', () => {
    migrationError$.next({
      error: {
        id: 'e2',
        code: 'MIGRATION_FAILED',
        message: 'boom',
        technical_details: 'Traceback...\n  File "app.py", line 1',
      },
      table_name: '',
      stage: 'MIGRATE',
    });
    expect(service.errors()[0].technicalDetails).toBeUndefined();
  });

  it('should load persisted errors via GET /api/errors', () => {
    service.load('sess-1', 'developer');

    const req = httpMock.expectOne(
      `${environment.apiUrl}/api/errors?session_id=sess-1&role=developer`,
    );
    expect(req.request.method).toBe('GET');
    req.flush({
      data: [
        {
          id: 'e1',
          code: 'MIGRATION_FAILED',
          message: 'boom',
          table_name: 'orders',
          stage: 'MIGRATE',
          actionable_for: 'developer',
          retryable: true,
          blocking: false,
          technical_details: null,
          status: 'active',
          created_at: '2026-06-12T00:00:00Z',
        },
      ],
    });

    expect(service.errors()).toHaveLength(1);
    expect(service.errors()[0].tableName).toBe('orders');
  });

  it('should dismiss error by id via PATCH /api/errors/:id/dismiss', () => {
    service.handleError(makeError({ id: 'e1' }));
    service.handleError(makeError({ id: 'e2' }));

    service.dismissError('e1');

    const req = httpMock.expectOne(`${environment.apiUrl}/api/errors/e1/dismiss`);
    expect(req.request.method).toBe('PATCH');
    req.flush({ data: {} });

    expect(service.errors()).toHaveLength(1);
    expect(service.errors()[0].id).toBe('e2');
  });
});
