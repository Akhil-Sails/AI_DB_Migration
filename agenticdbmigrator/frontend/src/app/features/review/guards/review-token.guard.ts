import { inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, map, of } from 'rxjs';
import { environment } from '../../../../environments/environment';
import { ReviewSessionService } from '../review-session.service';

interface ValidateTokenResponse {
  data: { valid: boolean; role?: string; session_id?: string };
}

/** Guards `/review`: requires a `?token=` that the backend recognizes as active. */
export const reviewTokenGuard: CanActivateFn = (route) => {
  const http = inject(HttpClient);
  const router = inject(Router);
  const reviewSession = inject(ReviewSessionService);

  const token = route.queryParamMap.get('token');
  if (!token) {
    return of(router.createUrlTree(['/review-expired']));
  }

  return http
    .get<ValidateTokenResponse>(`${environment.apiUrl}/api/sessions/validate-token`, {
      params: { token },
    })
    .pipe(
      map((response) => {
        if (!response.data.valid) {
          return router.createUrlTree(['/review-expired']);
        }
        reviewSession.setToken(token);
        if (response.data.session_id) {
          reviewSession.setSessionId(response.data.session_id);
        }
        reviewSession.setRole(response.data.role || 'tech_lead');
        return true;
      }),
      catchError(() => of(router.createUrlTree(['/review-expired']))),
    );
};
