import { Injectable, OnDestroy, signal } from '@angular/core';
import { Observable, Subject } from 'rxjs';
import { io, Socket } from 'socket.io-client';
import { environment } from '../../../environments/environment';

@Injectable({ providedIn: 'root' })
export class SocketService implements OnDestroy {
  // Initialize the socket immediately at construction time so that services
  // injected before App.constructor() (e.g. ActionItemsService, ReviewService)
  // can register event handlers on a live Socket instance.
  private socket: Socket = this._createSocket();
  readonly isReconnecting = signal(false);
  // True only while the socket is actually connected. Distinct from
  // `!isReconnecting`, which reads true before the very first connect.
  readonly isConnected = signal(false);
  private _resync$ = new Subject<void>();
  readonly resync$ = this._resync$.asObservable();

  constructor() {
    // 'connect' fires on both the initial connection and after every successful
    // reconnect, so it replaces the unreliable manager-level 'reconnect' event
    // for triggering state resync. Using a single handler avoids double-firing
    // when socket.io emits both 'reconnect' and 'connect' during recovery.
    this.socket.on('connect', () => {
      this.isReconnecting.set(false);
      this.isConnected.set(true);
      this._resync$.next();
    });
    this.socket.on('disconnect', () => {
      this.isReconnecting.set(true);
      this.isConnected.set(false);
    });
  }

  // Kept for backward compat — socket is already open from construction.
  connect(): void {
    if (!this.socket.active && !this.socket.connected) {
      this.socket.connect();
    }
  }

  disconnect(): void {
    this.socket?.disconnect();
  }

  joinRoom(room: string): void {
    this.socket?.emit('join', room);
  }

  leaveRoom(room: string): void {
    this.socket?.emit('leave', room);
  }

  on<T>(event: string): Observable<T> {
    return new Observable<T>((observer) => {
      const handler = (data: T) => observer.next(data);
      this.socket?.on(event, handler);
      return () => this.socket?.off(event, handler);
    });
  }

  ngOnDestroy(): void {
    this.disconnect();
    this._resync$.complete();
  }

  private _createSocket(): Socket {
    // Use polling first, then upgrade to WebSocket.
    // This is the default Socket.IO strategy and is more reliable through
    // nginx reverse proxies than WebSocket-only mode.
    const opts = { transports: ['polling', 'websocket'] as string[] };

    // In production socketUrl is '' — use window.location.origin so the
    // client connects to the same host that served the page (nginx), rather
    // than relying on socket.io-client's empty-string resolution which can
    // produce the wrong path when the user is on a sub-route.
    if (!environment.socketUrl) {
      const origin = typeof window !== 'undefined' ? window.location.origin : '/';
      return io(origin, opts);
    }
    return io(environment.socketUrl, opts);
  }
}
