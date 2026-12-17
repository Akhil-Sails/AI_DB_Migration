import { TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';
import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';
import { SocketService } from './socket.service';

const mockSocket = {
  active: false,
  connected: false,
  on: vi.fn(),
  off: vi.fn(),
  emit: vi.fn(),
  disconnect: vi.fn(),
  connect: vi.fn(),
};

vi.mock('socket.io-client', () => ({
  io: vi.fn(() => mockSocket),
}));

describe('SocketService', () => {
  let service: SocketService;

  beforeEach(() => {
    vi.clearAllMocks();
    mockSocket.connected = false;

    TestBed.configureTestingModule({});
    service = TestBed.inject(SocketService);
  });

  afterEach(() => {
    TestBed.resetTestingModule();
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('should call connect and set up listeners', async () => {
    const { io } = await import('socket.io-client');
    service.connect();
    expect(io).toHaveBeenCalled();
    expect(mockSocket.on).toHaveBeenCalledWith('connect', expect.any(Function));
    expect(mockSocket.on).toHaveBeenCalledWith('disconnect', expect.any(Function));
  });

  it('should not reconnect if already connected', async () => {
    const { io } = await import('socket.io-client');
    service.connect();                  // first call — creates socket
    expect(io).toHaveBeenCalledTimes(1);
    mockSocket.connected = true;        // simulate connected state
    service.connect();                  // second call — should bail out early
    expect(io).toHaveBeenCalledTimes(1);
  });

  it('should emit join event on joinRoom', () => {
    service.connect();
    service.joinRoom('session:abc');
    expect(mockSocket.emit).toHaveBeenCalledWith('join', 'session:abc');
  });

  it('should emit leave event on leaveRoom', () => {
    service.connect();
    service.leaveRoom('session:abc');
    expect(mockSocket.emit).toHaveBeenCalledWith('leave', 'session:abc');
  });

  it('should return observable from on()', () => {
    service.connect();
    const obs = service.on<{ stage: string }>('pipeline:stage_changed');
    expect(obs).toBeDefined();
    expect(typeof obs.subscribe).toBe('function');
  });

  it('should unsubscribe socket listener on observable unsubscribe', () => {
    service.connect();
    const sub = service.on('test-event').subscribe();
    sub.unsubscribe();
    expect(mockSocket.off).toHaveBeenCalledWith('test-event', expect.any(Function));
  });

  it('isReconnecting should start false', () => {
    expect(service.isReconnecting()).toBe(false);
  });
});
