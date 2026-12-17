import { TestBed } from '@angular/core/testing';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { provideHttpClient } from '@angular/common/http';
import { Subject } from 'rxjs';
import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';
import { PipelineService } from './pipeline.service';
import { SocketService } from './socket.service';

describe('PipelineService', () => {
  let service: PipelineService;
  let stageChanged$: Subject<{ stage: string; previous_stage: string; timestamp: string }>;
  let resync$: Subject<void>;

  beforeEach(() => {
    stageChanged$ = new Subject();
    resync$ = new Subject();

    const mockSocket = {
      on: vi.fn((event: string) => {
        if (event === 'pipeline:stage_changed') return stageChanged$.asObservable();
        return new Subject().asObservable();
      }),
      isReconnecting: { set: vi.fn() },
      resync$: resync$.asObservable(),
      connect: vi.fn(),
    };

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useValue: mockSocket },
      ],
    });
    service = TestBed.inject(PipelineService);
  });

  afterEach(() => {
    TestBed.resetTestingModule();
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('should initialise currentStage to CONNECT', () => {
    expect(service.currentStage()).toBe('CONNECT');
  });

  it('should update currentStage via setStage()', () => {
    service.setStage('ANALYZE');
    expect(service.currentStage()).toBe('ANALYZE');
  });

  it('should update stage from pipeline:stage_changed socket event', () => {
    stageChanged$.next({ stage: 'PROPOSE', previous_stage: 'CLARIFY', timestamp: '' });
    expect(service.currentStage()).toBe('PROPOSE');
  });
});
