import { Component, OnDestroy, OnInit, effect, inject, signal, untracked } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { RouterLink } from '@angular/router';
import { environment } from '../../../../environments/environment';
import { tableIssues } from '../../../shared/pg-table-issues';
import { PipelineService } from '../../../core/services/pipeline.service';
import { DashboardService } from '../../dashboard/dashboard.service';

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
export class PgMigrationPanelComponent implements OnInit, OnDestroy {
  private http = inject(HttpClient);
  private pipeline = inject(PipelineService);
  private dashboard = inject(DashboardService);
  hasSession() { return !!this.dashboard.sessionId(); }
  // Copy, validation and the pipeline all depend on the mapping being approved (stage Load data or later).
  approved() { return ['MIGRATE', 'VALIDATE', 'COMPLETE'].includes(this.stage() ?? ''); }
  // One poll loop per kind: a second call replaces the pending timer instead of starting a parallel loop.
  private timers: Record<string, ReturnType<typeof setTimeout>> = {};
  private later(key: string, fn: () => void, ms: number) { clearTimeout(this.timers[key]); this.timers[key] = setTimeout(fn, ms); }
  ngOnDestroy() { Object.values(this.timers).forEach(clearTimeout); }
  readonly stage = this.pipeline.currentStage;
  api = `${environment.apiUrl}/api/pg`;
  readonly issues = tableIssues;

  open = signal(false);
  tab = signal<'connection' | 'compare' | 'mapping' | 'load' | 'validate'>('connection');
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

  /** Tables the Approve step refused because they are likely to fail loading (empty = nothing refused). */
  blocking = signal<{ source: string; reasons: string[] }[]>([]);

  constructor() {
    // A click on a stepper step opens that step's tab.
    effect(() => {
      const r = this.pipeline.pgTabRequest();
      if (r) { this.tab.set(r.tab); this.open.set(true); if (r.tab === 'load') this.pollCopy(); if (r.tab === 'validate') this.pollValidate(); }
    });
    // The pipeline stage says which step the person is on: open the panel at that step.
    effect(() => {
      const tabForStage: Record<string, 'connection' | 'compare' | 'mapping' | 'load' | 'validate'> = { CONNECT: 'connection', COMPARE: 'compare', MAP: 'mapping', REVIEW: 'mapping', APPROVE: 'mapping', MIGRATE: 'load', VALIDATE: 'validate', COMPLETE: 'validate' };
      const t = tabForStage[this.stage()];
      // Stay on the comparison report the person just ran instead of jumping to Mapping.
      if (t && !(t === 'mapping' && untracked(() => this.tab()) === 'compare' && untracked(() => this.report()))) { this.tab.set(t); this.open.set(true); if (t === 'load') this.pollCopy(); if (t === 'validate') this.pollValidate(); }
    });
  }

  ngOnInit() {
    this.http.get<any>(`${this.api}/connection`).subscribe({
      next: (r) => { if (r.data) this.conn = { ...this.conn, ...r.data, password: '' }; },
    });
    this.http.get<any>(`${this.api}/mapping`).subscribe({ next: (r) => this.mapping.set(r.data) });
    this.pollCopy();
  }

  private run<T>(req: import('rxjs').Observable<T>, ok: (r: T) => void) {
    this.busy.set(true); this.error.set('');
    req.subscribe({
      next: (r) => { ok(r); this.busy.set(false); this.pipeline.refresh(); },
      error: (e) => { this.error.set(e?.error?.error ?? e?.message ?? 'Request failed'); this.busy.set(false); },
    });
  }

  test() { this.run(this.http.post<any>(`${this.api}/connection/test`, {}), (r) => this.testResult.set(r.data)); }
  compare() { this.run(this.http.post<any>(`${this.api}/schema/compare`, {}), (r) => this.report.set(r.data)); }

  propose() {
    this.run(this.http.post<any>(`${this.api}/mapping/propose`, { use_llm: this.useLlm }), (r) => { this.mapping.set(r.data); this.loadDest(); });
  }
  approveMapping(acceptWarnings = false) {
    this.busy.set(true); this.error.set('');
    this.http.post<any>(`${this.api}/mapping/finalize`, { accept_warnings: acceptWarnings }).subscribe({
      next: () => { this.blocking.set([]); this.busy.set(false); this.pipeline.refresh(); },
      error: (e) => {
        this.busy.set(false);
        if (e?.status === 409 && e.error?.blocking) this.blocking.set(e.error.blocking);
        else this.error.set(e?.error?.error ?? e?.message ?? 'Request failed');
      },
    });
  }
  approveAnyway() {
    const n = this.blocking().length;
    if (confirm(`${n} table(s) are likely to fail loading (see the list). Approve the mapping anyway? Those tables will be reported as failed when the migration runs.`)) this.approveMapping(true);
  }
  // ── load data (row copy) ──
  copyTruncate = false;
  copy = signal<{ running: boolean; error?: string; tables: Record<string, { status: string; rows?: number; error?: string; skipped?: string; alerts?: { column: string; rows: number; used: string; why: string }[] }> } | null>(null);
  copyRows() {
    const msg = this.copyTruncate ? 'This EMPTIES the destination tables before loading. Continue?' : 'Copy rows for every approved table?';
    if (!confirm(msg)) return;
    this.run(this.http.post<any>(`${this.api}/copy`, { truncate: this.copyTruncate }), () => this.pollCopy());
  }
  pollCopy() {
    this.http.get<any>(`${this.api}/copy/status`).subscribe({
      next: (r) => {
        if (!r?.data) return;
        const was = this.copy()?.running;
        this.copy.set(r.data);
        if (r.data.running) this.later('copy', () => this.pollCopy(), 2000);
        else if (was || this.pipeline.currentStage() === 'MIGRATE') {
          // The copy ended: the backend may have moved the pipeline on. Ask now and once more shortly after.
          this.pipeline.refresh();
          if (was) this.later('copy-refresh', () => this.pipeline.refresh(), 1500);
        }
      },
      error: () => this.later('copy', () => this.pollCopy(), 5000), // the backend may be restarting: keep trying, slower
    });
  }
  // ── validate (source vs destination row counts), started by the person once Load data is reviewed ──
  val = signal<{ running: boolean; passed?: boolean; error?: string; tables: Record<string, { status: string; source?: number; dest?: number; error?: string }> } | null>(null);
  valFilter = 'all';
  startValidate() {
    if (!this.hasSession() || !this.approved()) return;
    const failed = this.copyList().filter((t) => t.status === 'failed').length;
    const msg = failed ? `${failed} table(s) failed to load and will show as mismatches. Start validation anyway?` : 'Compare source and destination row counts for every approved table?';
    if (!confirm(msg)) return;
    this.run(this.http.post<any>(`${this.api}/validate`, { session_id: this.dashboard.sessionId() }), () => this.pollValidate());
  }
  pollValidate() {
    this.http.get<any>(`${this.api}/validate/status`).subscribe({
      next: (r) => {
        if (!r?.data) return;
        const was = this.val()?.running;
        this.val.set(r.data);
        if (r.data.running) this.later('val', () => this.pollValidate(), 1500);
        else if (was) { this.pipeline.refresh(); this.later('val-refresh', () => this.pipeline.refresh(), 1500); }
      },
      error: () => this.later('val', () => this.pollValidate(), 5000),
    });
  }
  valList() { return Object.entries(this.val()?.tables ?? {}).map(([name, v]) => ({ name, ...v })); }
  valShown() { return this.valList().filter((t) => this.valFilter === 'all' || (this.valFilter === 'problems' ? t.status !== 'match' : t.status === this.valFilter)); }
  valCount(status: string) { return this.valList().filter((t) => t.status === status).length; }
  copyList() { return Object.entries(this.copy()?.tables ?? {}).map(([name, v]) => ({ name, ...v })); }
  copyFilter = 'all';
  copyQuery = '';
  /** Rows of the load table after the status filter ("alerts" = loaded with stand-in values) and the name search. */
  copyShown() {
    const q = this.copyQuery.trim().toLowerCase();
    return this.copyList().filter((t) =>
      (this.copyFilter === 'all' || (this.copyFilter === 'alerts' ? !!t.alerts?.length : t.status === this.copyFilter))
      && (!q || t.name.toLowerCase().includes(q)));
  }
  copyAlerts() { return this.copyList().reduce((n, t) => n + (t.alerts?.length ?? 0), 0); }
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

  // ── bulk selection (applies to the rows shown by the current filter) ──
  selected = signal<Set<string>>(new Set());
  /** Show only the selected rows, so a quick-select of 15 tables lists those 15, not all 336. */
  onlySel = false;
  private setSel(s: Set<string>) { this.selected.set(s); if (!s.size) this.onlySel = false; }
  isSel(t: TableMap): boolean { return this.selected().has(t.source); }
  toggleSel(t: TableMap) {
    const n = new Set(this.selected()); n.has(t.source) ? n.delete(t.source) : n.add(t.source); this.setSel(n);
  }
  allShownSelected(): boolean { const s = this.shown(); return s.length > 0 && s.every((t) => this.isSel(t)); }
  toggleAll() { this.setSel(this.allShownSelected() ? new Set() : new Set(this.shown().map((t) => t.source))); }
  clearSel() { this.setSel(new Set()); }
  /** Replace the selection with the shown rows that match a rule. */
  quickSelect(kind: string) {
    const rules: Record<string, (t: TableMap) => boolean> = {
      backup: (t) => t.looks_like_backup,
      nodest: (t) => !t.dest,
      exact: (t) => t.status === 'proposed' && t.confidence === 'exact',
      attention: (t) => this.issues(t).length > 0,
      all: () => true,
    };
    const rule = rules[kind];
    if (!rule) return;
    this.setSel(new Set(this.base().filter(rule).map((t) => t.source)));
    this.onlySel = this.selected().size > 0;
  }
  bulk(action: 'approve' | 'exclude' | 'include') {
    const known = new Set((this.mapping()?.tables ?? []).map((t) => t.source));
    const sources = [...this.selected()].filter((s) => known.has(s)); // a re-propose may have dropped some
    if (!sources.length || !confirm(`${action[0].toUpperCase() + action.slice(1)} ${sources.length} selected table(s)?`)) return;
    this.run(this.http.post<any>(`${this.api}/mapping/bulk`, { sources, action }), (r) => {
      this.mapping.update((m) => m && { ...m, tables: r.data.tables, summary: r.data.summary });
      const skipped = (r.data.skipped ?? []).map((x: any) => `${x.source} (${x.reason})`);
      this.seedMsg.set(`${r.data.applied} table(s) updated` + (skipped.length ? `, ${skipped.length} skipped — ${skipped.slice(0, 5).join('; ')}` : '.'));
      this.clearSel();
    });
  }

  destCols(t: TableMap): string[] { return this.destTables().find((d) => d.name === t.dest)?.columns.map((c) => c.name) ?? []; }
  /** Rows matching the status filter (what quick-select and select-all choose from). */
  base(): TableMap[] {
    const all = this.mapping()?.tables ?? [];
    return this.filter === 'all' ? all : all.filter((t) => t.status === this.filter);
  }
  shown(): TableMap[] { return this.onlySel ? this.base().filter((t) => this.isSel(t)) : this.base(); }
  count(status: string): number { return (this.mapping()?.tables ?? []).filter((t) => t.status === status).length; }
  toggle(t: TableMap) {
    this.expanded.set(this.expanded() === t.source ? null : t.source);
    if (!this.destTables().length) this.loadDest();
  }
  keys(o: object | null | undefined): string[] { return o ? Object.keys(o) : []; }
}
