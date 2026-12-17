import { inject } from '@angular/core';
import { Router, type CanActivateFn } from '@angular/router';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../environments/environment';
import { map, catchError, of } from 'rxjs';

export const initialGuard: CanActivateFn = () => {
  const router = inject(Router);
  const http = inject(HttpClient);
  
  return http.get<{data: any[]}>(`${environment.apiUrl}/api/projects`).pipe(
    map(res => {
      if (res.data && res.data.length > 0) {
        return router.parseUrl('/portfolio');
      }
      return router.parseUrl('/settings');
    }),
    catchError(() => of(router.parseUrl('/settings')))
  );
};
