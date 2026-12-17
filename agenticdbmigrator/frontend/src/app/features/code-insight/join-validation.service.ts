import { Injectable, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { CodeInsightService, JoinMismatch } from './code-insight.service';
import { SocketService } from '../../core/services/socket.service';

@Injectable({ providedIn: 'root' })
export class JoinValidationService {
  private codeInsightSvc = inject(CodeInsightService);
  private socketSvc = inject(SocketService);

  readonly validations = signal<JoinMismatch[]>([]);

  // Derived signals for the UI
  // Story 15.5: the default worklist is unreviewed AND high-confidence (actionable).
  // Unverified findings ("couldn't prove it") never enter the worklist — they collapse
  // into a single summary line so the Tech Lead only adjudicates near-certain bugs.
  readonly actionableValidations = computed(() =>
    this.validations().filter(v => v.status === 'unreviewed' && v.display_class === 'actionable')
  );

  readonly unverifiedValidations = computed(() =>
    this.validations().filter(v => v.display_class === 'unverified')
  );

  readonly unverifiedCount = computed(() => this.unverifiedValidations().length);

  // Grouped-by-reason counts for the collapsed summary line.
  readonly unverifiedSummary = computed(() => {
    const counts = new Map<string, number>();
    for (const v of this.unverifiedValidations()) {
      counts.set(v.category, (counts.get(v.category) ?? 0) + 1);
    }
    return Array.from(counts.entries()).map(([category, count]) => ({ category, count }));
  });

  readonly criticalValidations = computed(() =>
    this.validations().filter(v => v.severity === 'critical')
  );

  readonly unresolvedCriticalCount = computed(() =>
    this.criticalValidations().filter(v => v.status === 'unreviewed').length
  );

  readonly verifiedCount = computed(() =>
    this.validations().filter(v => v.status !== 'unreviewed').length
  );

  readonly totalActionable = computed(() =>
    this.actionableValidations().length
  );

  constructor() {
    // SocketService.on<T>(event) returns an Observable — subscribe to it (it does NOT
    // take a callback argument). The 2-arg form failed to compile (TS2554) and broke the
    // whole frontend build.
    this.socketSvc.on('join_validation:complete')
      .pipe(takeUntilDestroyed())
      .subscribe(() => {
        // Re-fetch validations when analysis completes
        this.refreshValidations();
      });

    this.socketSvc.on<{ finding_id: string; status: string }>('join_validation:decided')
      .pipe(takeUntilDestroyed())
      .subscribe(payload => {
        this.validations.update(items =>
          items.map(item =>
            item.id === payload.finding_id ? { ...item, status: payload.status as any } : item
          )
        );
      });
  }

  private currentSessionId: string | null = null;

  loadValidations(sessionId: string) {
    this.currentSessionId = sessionId;
    this.refreshValidations();
  }

  refreshValidations() {
    if (!this.currentSessionId) return;
    this.codeInsightSvc.getJoinValidations(this.currentSessionId).subscribe({
      next: (res) => this.validations.set(res.data),
      error: (err) => console.error('Failed to load join validations:', err)
    });
  }

  decide(findingId: string, decision: 'accept_fix' | 'keep_as_is' | 'not_a_bug', reason?: string) {
    if (!this.currentSessionId) return;
    this.codeInsightSvc.decideJoinValidation(this.currentSessionId, findingId, decision, reason).subscribe({
      next: (res) => {
        this.validations.update(items => 
          items.map(item => 
            item.id === findingId ? { ...item, status: res.data.status as any } : item
          )
        );
      },
      error: (err) => console.error('Decision failed:', err)
    });
  }

  acceptAllSuggestedFixes() {
    // Only accept criticals with a suggestion that are unreviewed
    const actionable = this.criticalValidations().filter(
      v => v.status === 'unreviewed' && !!v.suggestion
    );
    for (const validation of actionable) {
      this.decide(validation.id, 'accept_fix');
    }
  }
}
