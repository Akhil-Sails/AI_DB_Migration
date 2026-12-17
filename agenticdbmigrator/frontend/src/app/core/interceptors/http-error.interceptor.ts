import { HttpContextToken, HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, throwError } from 'rxjs';
import { ErrorResponse } from '../../shared/models/error.model';
import { ErrorService } from '../services/error.service';

/**
 * Set on requests where the caller handles errors in-place and must not show
 * a global error toast. Used for internal polling/validation calls (e.g. session
 * resync, clarify-questions prefetch) where a 404 is expected and handled silently.
 */
export const SILENT_ERROR = new HttpContextToken<boolean>(() => false);

export const httpErrorInterceptor: HttpInterceptorFn = (req, next) => {
  const errorService = inject(ErrorService);

  return next(req).pipe(
    catchError((httpError: HttpErrorResponse) => {
      if (!req.context.get(SILENT_ERROR)) {
        const error: ErrorResponse = {
          id: crypto.randomUUID(),
          code: String(httpError.status),
          message: extractMessage(httpError),
          timestamp: new Date().toISOString(),
        };
        errorService.handleError(error);
      }
      return throwError(() => httpError);
    }),
  );
};

function extractMessage(err: HttpErrorResponse): string {
  if (err.error?.message) return String(err.error.message);
  if (err.error?.error) return String(err.error.error);
  if (err.error?.detail) return String(err.error.detail); // FastAPI HTTPException format
  if (err.status === 0) return 'Network error — check your connection';
  if (err.status === 401) return 'Unauthorized';
  if (err.status === 403) return 'Forbidden';
  if (err.status === 404) return 'Resource not found';
  if (err.status >= 500) return 'Server error — please try again';
  return err.statusText || 'Unknown error';
}
