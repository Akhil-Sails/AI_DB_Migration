import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router, UrlTree } from '@angular/router';
import { Observable, firstValueFrom } from 'rxjs';
import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { environment } from '../../../../environments/environment';
import { ReviewSessionService } from '../review-session.service';
import { reviewTokenGuard } from './review-token.guard';

function runGuard(token: string | null) {
  const route: any = {
    queryParamMap: { get: (key: string) => (key === 'token' ? token : null) },
  };
  return TestBed.runInInjectionContext(() => reviewTokenGuard(route, {} as any));
}

describe('reviewTokenGuard', () => {
  let httpMock: HttpTestingController;
  let router: Router;
  let reviewSession: ReviewSessionService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    httpMock = TestBed.inject(HttpTestingController);
    router = TestBed.inject(Router);
    reviewSession = TestBed.inject(ReviewSessionService);
  });

  afterEach(() => {
    httpMock.verify();
  });

  it('redirects to /review-expired when no token is present', async () => {
    const result = await firstValueFrom(runGuard(null) as Observable<boolean | UrlTree>);
    expect((result as UrlTree).toString()).toContain('/review-expired');
  });

  it('allows activation and stores token when valid', async () => {
    const result$ = runGuard('good-token') as any;
    const resultPromise = firstValueFrom(result$);

    const req = httpMock.expectOne(
      (r) => r.url === `${environment.apiUrl}/api/sessions/validate-token`,
    );
    expect(req.request.params.get('token')).toBe('good-token');
    req.flush({ data: { valid: true, role: 'tech_lead', session_id: 'sess-1' } });

    const result = await resultPromise;
    expect(result).toBe(true);
    expect(reviewSession.token()).toBe('good-token');
    expect(reviewSession.sessionId()).toBe('sess-1');
  });

  it('redirects to /review-expired when token is invalid', async () => {
    const result$ = runGuard('bad-token') as any;
    const resultPromise = firstValueFrom(result$);

    const req = httpMock.expectOne(
      (r) => r.url === `${environment.apiUrl}/api/sessions/validate-token`,
    );
    req.flush({ data: { valid: false } });

    const result = await resultPromise;
    expect((result as UrlTree).toString()).toContain('/review-expired');
  });

  it('redirects to /review-expired when validation request errors', async () => {
    const result$ = runGuard('error-token') as any;
    const resultPromise = firstValueFrom(result$);

    const req = httpMock.expectOne(
      (r) => r.url === `${environment.apiUrl}/api/sessions/validate-token`,
    );
    req.flush('error', { status: 500, statusText: 'Server Error' });

    const result = await resultPromise;
    expect((result as UrlTree).toString()).toContain('/review-expired');
  });
});
