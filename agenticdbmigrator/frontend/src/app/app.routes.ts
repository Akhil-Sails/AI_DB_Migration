import { Routes } from '@angular/router';
import { reviewTokenGuard } from './features/review/guards/review-token.guard';
import { initialGuard } from './core/guards/initial.guard';

export const routes: Routes = [
  { path: '', canActivate: [initialGuard], children: [] },
  {
    path: 'portfolio',
    loadComponent: () =>
      import('./features/portfolio/portfolio.component').then(
        (m) => m.PortfolioComponent,
      ),
  },
  {
    path: 'resolution-desk',
    loadComponent: () =>
      import('./features/resolution-desk/resolution-desk.component').then(
        (m) => m.ResolutionDeskComponent,
      ),
  },
  {
    path: 'dashboard',
    loadComponent: () =>
      import('./features/command-center/command-center.component').then(
        (m) => m.CommandCenterComponent,
      ),
  },
  {
    path: 'review',
    canActivate: [reviewTokenGuard],
    loadComponent: () =>
      import('./features/review/review.component').then(
        (m) => m.ReviewComponent,
      ),
  },
  {
    path: 'review-expired',
    loadComponent: () =>
      import('./features/review/review-expired/review-expired.component').then(
        (m) => m.ReviewExpiredComponent,
      ),
  },
  {
    path: 'action-items',
    loadComponent: () =>
      import('./features/action-items/action-items.component').then(
        (m) => m.ActionItemsComponent,
      ),
  },
  {
    path: 'settings',
    loadComponent: () =>
      import('./features/settings/settings.component').then(
        (m) => m.SettingsComponent,
      ),
  },
  {
    path: 'validation',
    loadComponent: () =>
      import('./features/validation/validation-report.component').then(
        (m) => m.ValidationReportComponent,
      ),
  },
  {
    path: 'llm-telemetry',
    loadComponent: () =>
      import('./features/llm-telemetry/llm-telemetry.component').then(
        (m) => m.LlmTelemetryComponent,
      ),
  },
  {
    path: 'data-quality-triage',
    loadComponent: () =>
      import('./features/data-quality-triage/data-quality-triage.component').then(
        (m) => m.DataQualityTriageComponent,
      ),
  },
  {
    path: 'scan',
    loadComponent: () =>
      import('./features/readiness-scan/readiness-scan.component').then(
        (m) => m.ReadinessScanComponent,
      ),
  },
  {
    path: 'scan/shared/:token',
    loadComponent: () =>
      import('./features/readiness-scan/readiness-scan.component').then(
        (m) => m.ReadinessScanComponent,
      ),
  },
  {
    path: 'scan-telemetry',
    loadComponent: () =>
      import('./features/scan-telemetry/scan-telemetry.component').then(
        (m) => m.ScanTelemetryComponent,
      ),
  },
  { path: '**', redirectTo: 'settings' },
];
