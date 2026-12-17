import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  Input,
  OnChanges,
  OnInit,
  SimpleChanges,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { SocketService } from '../../core/services/socket.service';
import { AggregateReviewService } from './aggregate-review.service';
import type { ProposedAggregate } from './aggregate-review.model';

@Component({
  selector: 'app-aggregate-review-panel',
  templateUrl: './aggregate-review-panel.component.html',
  styleUrl: './aggregate-review-panel.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [FormsModule],
})
export class AggregateReviewPanelComponent implements OnInit, OnChanges {
  @Input({ required: true }) sessionId!: string;
  @Input() isReviewPhase = false;

  readonly svc = inject(AggregateReviewService);
  private socket = inject(SocketService);
  private destroyRef = inject(DestroyRef);

  // Local editable copies — keyed by aggregate id
  readonly editedNames = signal<Record<string, string>>({});
  readonly editedSkip  = signal<Record<string, boolean>>({});

  // Signal mirror of isReviewPhase so canApprove computed re-evaluates
  // when the @Input() changes (plain properties are invisible to computed()).
  private readonly _reviewPhase = signal(false);

  readonly aggregates = this.svc.proposedAggregates;
  readonly orphans    = this.svc.orphanedAggregates;
  readonly loading    = this.svc.loading;
  readonly approving  = this.svc.approving;
  readonly error      = this.svc.error;

  readonly nonSkipCount = computed(() =>
    this.aggregates().filter((a) => !this._isSkipped(a)).length,
  );

  // Undecided orphans are no longer required to unblock approval —
  // approveAll() auto-excludes any orphan the Tech Lead didn't explicitly decide on.
  readonly canApprove = computed(
    () =>
      this._reviewPhase() &&
      this.aggregates().length > 0 &&
      !this.approving() &&
      // every non-skipped aggregate must have a non-empty index name
      this.aggregates()
        .filter((a) => !this._isSkipped(a))
        .every((a) => (this._indexName(a) ?? '').trim().length > 0),
  );

  ngOnInit(): void {
    this._loadAndSubscribe();
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['isReviewPhase']) {
      // Keep signal mirror in sync so canApprove() computed re-evaluates
      this._reviewPhase.set(this.isReviewPhase);
    }
    if (changes['sessionId'] && !changes['sessionId'].firstChange) {
      // New session — clear stale data from previous run before reloading
      this.svc.clear();
      this._loadAndSubscribe();
    }
    if (changes['isReviewPhase'] && !changes['isReviewPhase'].firstChange
        && this.isReviewPhase) {
      // Entering review phase — state checkpoint now has proposed_aggregates with
      // correct IDs. Reload to replace any socket-only data (which may lack id).
      this.svc.loadAggregates(this.sessionId);
    }
  }

  private _loadAndSubscribe(): void {
    this.svc.loadAggregates(this.sessionId);

    // Listen for real-time proposals during AGGREGATE_DISCOVERY phase
    this.socket
      .on<ProposedAggregate>('aggregate:proposed')
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((data) => this.svc.onAggregateProposed(data));
  }

  _indexName(agg: ProposedAggregate): string {
    return this.editedNames()[agg.id] ?? agg.index_name ?? '';
  }

  _isSkipped(agg: ProposedAggregate): boolean {
    const edited = this.editedSkip();
    return agg.id in edited ? edited[agg.id] : agg.skip;
  }

  onIndexNameChange(agg: ProposedAggregate, value: string): void {
    this.editedNames.update((m) => ({ ...m, [agg.id]: value }));
  }

  onSkipToggle(agg: ProposedAggregate, checked: boolean): void {
    this.editedSkip.update((m) => ({ ...m, [agg.id]: checked }));
  }

  async approveAll(): Promise<void> {
    if (!this.canApprove()) return;

    const edits = this.aggregates().map((agg) => ({
      id: agg.id,
      index_name: this._indexName(agg),
      skip: this._isSkipped(agg),
    }));

    await this.svc.approve({
      session_id: this.sessionId,
      aggregates: edits,
      notes: [],
    });
  }

  decideOrphan(orphan: ProposedAggregate, decision: 'include' | 'skip', indexName?: string): void {
    this.svc.decideOrphan(this.sessionId, orphan.id, decision, indexName);
  }
}
