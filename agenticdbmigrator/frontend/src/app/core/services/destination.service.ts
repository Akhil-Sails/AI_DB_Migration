import { Injectable, computed, signal } from '@angular/core';

export type DestinationEngine = 'elasticsearch' | 'postgresql';
const KEY = 'destinationEngine';

/** The destination DB chosen in Settings; every screen reads its label from here. */
@Injectable({ providedIn: 'root' })
export class DestinationService {
  readonly engine = signal<DestinationEngine>(localStorage.getItem(KEY) === 'postgresql' ? 'postgresql' : 'elasticsearch');
  readonly label = computed(() => (this.engine() === 'postgresql' ? 'PostgreSQL' : 'Elasticsearch'));
  readonly short = computed(() => (this.engine() === 'postgresql' ? 'PG' : 'ES'));

  set(value: string): void {
    const e: DestinationEngine = value === 'postgresql' ? 'postgresql' : 'elasticsearch';
    this.engine.set(e);
    localStorage.setItem(KEY, e);
  }
}
