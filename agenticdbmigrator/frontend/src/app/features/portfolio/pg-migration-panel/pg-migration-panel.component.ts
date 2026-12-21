import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { RouterLink } from '@angular/router';
import { environment } from '../../../../environments/environment';
import { tableIssues } from '../../../shared/pg-table-issues';

interface PgConn { host: string; port: number; database: string; username: string; password: string; schema_name: string; }
interface ColMap { source: string; dest: string | null; confidence: string; type_level: string; issues: string[]; }
interface TableMap {
  source: string; dest: string | null; confidence: string; status: string; reason: string;
  looks_like_backup: boolean; source_has_pk: boolean; columns: ColMap[]; dest_required_unmapped: string[];
}
interface MappingView {
  destination_schema_exists: boolean; tables: TableMap[]; llm: { used: boolean; skipped_reason: string | null; last_error?: string | null; failed_batches?: number };
  summary: Record<string, number | boolean>;
}
interface DestTable { name: string; columns: { name: string }[]; }

@Component({
  selector: 'app-pg-migration-panel',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  templateUrl: './pg-migration-panel.component.html',
  styleUrls: ['./pg-migration-panel.component.scss'],
})
export class PgMigrationPanelComponent implements OnInit {
  private http = inject(HttpClient);
  api = `${environment.apiUrl}/api/pg`;
  readonly issues = tableIssues;

  open = signal(false);
  tab = signal<'connection' | 'compare' | 'mapping'>('connection');
  busy = signal(false);
  error = signal('');

  conn: PgConn = { host: '', port: 5432, database: '', username: '', password: '', schema_name: 'public' };
  testResult = signal<any>(null);
  report = signal<any>(null);
  mapping = signal<MappingView | null>(null);
  destTables = signal<DestTable[]>([]);
  expanded = signal<string | null>(null);
  seedMsg = signal('');
  useLlm = false;
  filter = 'all';

  ngOnInit() {
    this.http.get<any>(`${this.api}/connection`).subscribe({
      next: (r) => { if (r.data) this.conn = { ...this.conn, ...r.data, password: '' }; },
    });
    this.http.get<any>(`${this.api}/mapping`).subscribe({ next: (r) => this.mapping.set(r.data) });
  }

  private run<T>(req: import('rxjs').Observable<T>, ok: (r: T) => void) {
    this.busy.set(true); this.error.set('');
    req.subscribe({
      next: (r) => { ok(r); this.busy.set(false); },
      error: (e) => { this.error.set(e?.error?.error ?? e?.message ?? 'Request failed'); this.busy.set(false); },
    });
  }

  test() { this.run(this.http.post<any>(`${this.api}/connection/test`, {}), (r) => this.testResult.set(r.data)); }
  compare() { this.run(this.http.post<any>(`${this.api}/schema/compare`, {}), (r) => this.report.set(r.data)); }

  propose() {
    this.run(this.http.post<any>(`${this.api}/mapping/propose`, { use_llm: this.useLlm }), (r) => { this.mapping.set(r.data); this.loadDest(); });
  }
  loadDest() { this.http.get<any>(`${this.api}/schema`).subscribe({ next: (r) => this.destTables.set(r.data?.tables ?? []) }); }

  edit(t: TableMap, body: Record<string, unknown>) {
    this.run(this.http.patch<any>(`${this.api}/mapping/table`, { source_table: t.source, ...body }), (r) => {
      this.mapping.update((m) => m && { ...m, tables: m.tables.map((x) => (x.source === t.source ? r.data.table : x)), summary: r.data.summary });
    });
  }
  setDest(t: TableMap, dest: string) { dest ? this.edit(t, { dest_table: dest }) : this.edit(t, { clear_dest: true }); }
  setStatus(t: TableMap, status: string) { this.edit(t, { status }); }
  setCol(t: TableMap, c: ColMap, dest: string) { this.edit(t, { columns: { [c.source]: dest || null } }); }
  seedLegacy() {
    this.run(this.http.post<any>(`${this.api}/mapping/seed-legacy`, {}), (r) => {
      const skipped = r.data.results.filter((x: any) => !x.applied).map((x: any) => `${x.source} (${x.reason})`);
      this.seedMsg.set(`Seeded ${r.data.applied} table pairs from legacy keys.` + (skipped.length ? ` Skipped: ${skipped.join('; ')}.` : ''));
      this.http.get<any>(`${this.api}/mapping`).subscribe({ next: (m) => { this.mapping.set(m.data); this.filter = 'proposed'; } });
    });
  }
  /** Rows in the current filter that have no destination (candidates for "create new table"). */
  unmatched(): TableMap[] { return this.shown().filter((t) => !t.dest); }
  createTables(rows: TableMap[]) {
    if (!rows.length || !confirm(`Create ${rows.length} new table(s) in the destination database from the source schema, and map them?\n\nThis runs CREATE TABLE on the destination. Tables are then "proposed"; approve them to load their data.`)) return;
    this.run(this.http.post<any>(`${this.api}/mapping/create-tables`, { sources: rows.map((t) => t.source) }), (r) => {
      const errs = r.data.errors.map((e: any) => `${e.source}: ${e.detail}`);
      this.seedMsg.set(`Created ${r.data.created} destination table(s)` + (errs.length ? `, ${errs.length} skipped — ${errs.slice(0, 5).join('; ')}` : '.'));
      this.http.get<any>(`${this.api}/mapping`).subscribe({ next: (m) => this.mapping.set(m.data) });
      this.loadDest();
    });
  }
  importCrosswalk(ev: Event) {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    file.text().then((csv) => {
      this.run(this.http.post<any>(`${this.api}/mapping/crosswalk`, { csv }), (r) => {
        const errs = r.data.errors.map((e: any) => `${e.source}: ${e.detail}`);
        this.seedMsg.set(`Crosswalk imported: ${r.data.applied} rows applied` + (errs.length ? `, ${errs.length} rejected — ${errs.slice(0, 5).join('; ')}` : '.'));
        this.http.get<any>(`${this.api}/mapping`).subscribe({ next: (m) => this.mapping.set(m.data) });
      });
      input.value = '';
    });
  }
  approveClean() {
    this.run(this.http.post<any>(`${this.api}/mapping/approve`, { confidences: ['exact', 'generated'] }), () =>
      this.http.get<any>(`${this.api}/mapping`).subscribe({ next: (r) => this.mapping.set(r.data) }));
  }

  destCols(t: TableMap): string[] { return this.destTables().find((d) => d.name === t.dest)?.columns.map((c) => c.name) ?? []; }
  shown(): TableMap[] {
    const all = this.mapping()?.tables ?? [];
    return this.filter === 'all' ? all : all.filter((t) => t.status === this.filter);
  }
  count(status: string): number { return (this.mapping()?.tables ?? []).filter((t) => t.status === status).length; }
  toggle(t: TableMap) {
    this.expanded.set(this.expanded() === t.source ? null : t.source);
    if (!this.destTables().length) this.loadDest();
  }
  keys(o: object | null | undefined): string[] { return o ? Object.keys(o) : []; }
}
