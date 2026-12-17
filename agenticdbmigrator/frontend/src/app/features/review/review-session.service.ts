import { Injectable, signal } from '@angular/core';

/** Holds the Tech Lead's review token + session ID for the lifetime of the `/review` session. */
@Injectable({ providedIn: 'root' })
export class ReviewSessionService {
  readonly token = signal<string | null>(null);
  readonly sessionId = signal<string | null>(null);
  readonly role = signal<string>('developer');

  setToken(token: string): void {
    this.token.set(token);
  }

  setSessionId(sessionId: string): void {
    this.sessionId.set(sessionId);
  }

  setRole(role: string): void {
    this.role.set(role);
  }
}
