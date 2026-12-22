import { HttpInterceptorFn } from '@angular/common/http';

/**
 * Tells the backend which migration a request is for, so it uses that migration's own source,
 * destination and LLM settings. Not sent from Settings/Portfolio: those pages edit the global
 * defaults for a new migration, or name the migration in the URL themselves.
 *
 * Reads the id DashboardService mirrors into localStorage rather than injecting that service:
 * DashboardService makes HTTP calls itself, so injecting it here would wait on itself.
 */
export const sessionScopeInterceptor: HttpInterceptorFn = (req, next) => {
  const page = location.pathname;
  if (page.startsWith('/settings') || page.startsWith('/portfolio') || page === '/') return next(req);
  const sid = localStorage.getItem('agenticdb_session_id');
  return next(sid ? req.clone({ setHeaders: { 'X-Session-Id': sid } }) : req);
};
