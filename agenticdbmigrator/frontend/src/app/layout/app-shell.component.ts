import { Component, computed, inject } from '@angular/core';
import { DestinationService } from '../core/services/destination.service';
import { toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map, startWith } from 'rxjs';
import { ActionItemsService } from '../features/action-items/action-items.service';
import { ReviewService } from '../features/review/review.service';
import { ReviewSessionService } from '../features/review/review-session.service';
import { RunningStepComponent } from '../shared/components/running-step/running-step.component';
import { SocketService } from '../core/services/socket.service';
const ROUTE_NAMES: ReadonlyArray<[prefix: string, name: string]> = [
  ['/dashboard', 'Command Center'],
  ['/portfolio', 'Projects Portfolio'],
  ['/resolution-desk', 'Resolution Desk'],
  ['/llm-telemetry', 'LLM Telemetry'],
  ['/review-expired', 'Review Expired'],
  ['/review', 'Mapping Review'],
  ['/action-items', 'Action Items'],
  ['/settings', 'Settings'],
  ['/validation', 'Validation Report'],
];

function _routeName(url: string): string {
  const path = url.split('?')[0];
  const match = ROUTE_NAMES.find(([prefix]) => path === prefix || path.startsWith(`${prefix}/`));
  return match ? match[1] : 'AgenticDBMigrator';
}

@Component({
  selector: 'app-shell',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive, RunningStepComponent],
  templateUrl: './app-shell.component.html',
  styleUrl: './app-shell.component.scss',
})
export class AppShellComponent {
  readonly dest = inject(DestinationService);
  private router = inject(Router);
  private actionItemsService = inject(ActionItemsService);
  private reviewService = inject(ReviewService);
  private reviewSession = inject(ReviewSessionService);
  private socket = inject(SocketService);

  readonly isTechLead = computed(() => this.reviewSession.role() === 'tech_lead');

  readonly routeAnnouncement = toSignal(
    this.router.events.pipe(
      filter((e) => e instanceof NavigationEnd),
      map((e) => `AgenticDBMigrator — ${_routeName((e as NavigationEnd).urlAfterRedirects)}`),
    ),
    { initialValue: '' },
  );

  readonly currentUrl = toSignal(
    this.router.events.pipe(
      filter((e) => e instanceof NavigationEnd),
      map((e) => (e as NavigationEnd).urlAfterRedirects),
      startWith(this.router.url),
    ),
    { initialValue: this.router.url },
  );

  // Single source of truth (ROUTE_NAMES) shared with the screen-reader route
  // announcement below, so adding a route in one place keeps both in sync
  // instead of silently falling back to "Command Center" for unmapped routes.
  readonly activeViewTitle = computed(() => {
    const url = this.currentUrl().split('?')[0];
    if (url === '/') return 'Projects Portfolio';
    return _routeName(url);
  });

  readonly pendingItemCount = this.actionItemsService.pendingCount;
  readonly pendingMappingCount = this.reviewService.pendingCount;
  readonly approvedMappingCount = this.reviewService.approvedCount;

  readonly isOnline = computed(() => this.socket.isConnected());
  // Several migrations can run at once; one global stepper there would not say which it belongs to (each card shows its own progress).
  readonly isPortfolio = computed(() => { const u = this.currentUrl().split('?')[0]; return u === '/' || u.startsWith('/portfolio'); });
  readonly isCommandCenter = computed(() => this.currentUrl().startsWith('/dashboard'));

  isCurrentRoute(path: string): 'page' | null {
    return this.currentUrl().startsWith(path) ? 'page' : null;
  }
}
