import { Component, OnDestroy, OnInit, computed, effect, inject, signal, untracked } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { RouterLink } from '@angular/router';
import { environment } from '../../../../environments/environment';
import { tableIssues } from '../../../shared/pg-table-issues';
import { PipelineService } from '../../../core/services/pipeline.service';
import { DashboardService } from '../../dashboard/dashboard.service';

interface PgConn { host: string; port: number; database: string; username: string; password: string; schema_name: string; naming?: string; }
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
interface PiiMask { keep_first: number; keep_last: number; char: string; keep_separators: boolean; keep_domain: boolean; }
type PiiKeyed = 'hash' | 'encrypt' | 'source';
interface KeyedSettings {
  algorithm: string; key_source: string; env?: string; file?: string; vault_url?: string; secret_name?: string;
  nonce?: string; per_column?: boolean; key_set: boolean; fingerprint: string | null; problem: string | null;
}
type KeyedDraft = KeyedSettings & { key: string }; // key is write-only: never filled from the server
interface PiiOptions {
  hash_algorithms: Record<string, string>; encrypt_algorithms: Record<string, string>; key_sources: Record<string, string>;
  source?: { algorithms?: Record<string, string>; key_sources?: Record<string, string> };
  nonce_modes: Record<string, string>; mask_presets: Record<string, { label: string; mask: PiiMask }>; mask_limits: Record<string, number>;
}
interface PiiRow {
  key: string; table: string; column: string; dest_table: string; dest_column: string; source_type: string; dest_type: string;
  detected: boolean; pii: boolean; category: string; method: string; allowed: string[]; mask: PiiMask; source_encrypted?: boolean;
}
interface PiiView {
  rows: PiiRow[]; summary: Record<string, number>; approved: boolean; mapping_approved: boolean;
  methods: Record<string, string>; categories: string[];
  settings: Partial<Record<PiiKeyed, KeyedSettings>>; options: PiiOptions; key_problems: { method: PiiKeyed; problem: string }[];
}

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
  tab = signal<'connection' | 'compare' | 'mapping' | 'pii' | 'load' | 'validate'>('connection');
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
      const tabForStage: Record<string, 'connection' | 'compare' | 'mapping' | 'pii' | 'load' | 'validate'> = { CONNECT: 'connection', COMPARE: 'compare', MAP: 'mapping', REVIEW: 'mapping', APPROVE: 'mapping', MIGRATE: 'load', VALIDATE: 'validate', COMPLETE: 'validate' };
      const stage = this.stage();
      untracked(() => this.reloadStale(stage));
      if (this.stage() === 'APPROVE') untracked(() => this.loadPii(true));
      const t = tabForStage[this.stage()];
      // Stay on the comparison report the person just ran instead of jumping to Mapping.
      if (t && !(t === 'mapping' && untracked(() => this.tab()) === 'compare' && untracked(() => this.report()))) { this.tab.set(t); this.open.set(true); if (t === 'load') this.pollCopy(); if (t === 'validate') this.pollValidate(); }
    });
  }

  /** The panel is built before a new migration's connection is saved: load what it is still missing when the stage moves. */
  private reloadStale(stage: string) {
    if (!this.conn.host) this.http.get<any>(`${this.api}/connection`).subscribe({ next: (r) => { if (r.data) this.conn = { ...this.conn, ...r.data, password: '' }; } });
    if (!this.mapping() && ['REVIEW', 'APPROVE', 'MIGRATE', 'VALIDATE', 'COMPLETE'].includes(stage)) {
      this.http.get<any>(`${this.api}/mapping`).subscribe({ next: (r) => this.mapping.set(r.data) });
    }
  }

  ngOnInit() {
    this.http.get<any>(`${this.api}/connection`).subscribe({
      next: (r) => { if (r.data) this.conn = { ...this.conn, ...r.data, password: '' }; },
    });
    this.http.get<any>(`${this.api}/mapping`).subscribe({ next: (r) => this.mapping.set(r.data) });
    this.loadPii();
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

  readonly namings = [
    { v: 'snake', label: 'snake_case', eg: 'order_item' }, { v: 'camel', label: 'camelCase', eg: 'orderItem' },
    { v: 'pascal', label: 'PascalCase', eg: 'OrderItem' }, { v: 'keep', label: 'Keep source spelling', eg: 'OrderItem' },
  ];
  // Chosen before the tables exist. Names already proposed with the old spelling are dropped (the person proposes again).
  setNaming(v: string) {
    if (this.mapping() && !confirm('Changing the naming convention discards the current proposal. Continue?')) return;
    this.run(this.http.put<any>(`${this.api}/naming`, { naming: v }), (r) => {
      this.conn = { ...this.conn, naming: r.data.naming };
      if (r.data.reset) { this.mapping.set(null); this.pipeline.refresh(); }
    });
  }
  propose() {
    this.run(this.http.post<any>(`${this.api}/mapping/propose`, { use_llm: this.useLlm }), (r) => { this.mapping.set(r.data); this.loadDest(); });
  }
  approveMapping(acceptWarnings = false) {
    this.busy.set(true); this.error.set('');
    this.http.post<any>(`${this.api}/mapping/finalize`, { accept_warnings: acceptWarnings }).subscribe({
      next: () => { this.blocking.set([]); this.busy.set(false); this.pipeline.refresh(); this.loadPii(true); },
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
  // ── PII protection: review what was found, correct it, choose a method per column, approve ──
  pii = signal<PiiView | null>(null);
  piiQuery = '';
  piiScope: 'pii' | 'unprotected' | 'detected' | 'all' = 'pii';
  piiCat = '';
  piiMethod = '';
  piiSel = signal<Set<string>>(new Set());
  readonly piiLimit = 200;
  bulkMethod = '';
  loadPii(openIfDue = false) {
    this.http.get<any>(`${this.api}/pii`).subscribe({
      next: (r) => {
        this.piiDraftFrom(r.data.settings);
        this.pii.set(r.data);
        if (openIfDue && r.data.mapping_approved && !r.data.approved) { this.tab.set('pii'); this.open.set(true); }
      },
      error: () => this.pii.set(null), // no mapping yet
    });
  }
  piiMatching(): PiiRow[] {
    const q = this.piiQuery.trim().toLowerCase();
    return (this.pii()?.rows ?? []).filter((r) =>
      (this.piiScope === 'all' || (this.piiScope === 'pii' ? r.pii || !!r.source_encrypted : this.piiScope === 'detected' ? r.detected : (r.pii || !!r.source_encrypted) && r.method === 'none'))
      && (!this.piiCat || r.category === this.piiCat) && (!this.piiMethod || r.method === this.piiMethod)
      && (!q || r.key.toLowerCase().includes(q)));
  }
  piiShown(): PiiRow[] { return this.piiMatching().slice(0, this.piiLimit); }
  piiToggle(k: string) { const n = new Set(this.piiSel()); n.has(k) ? n.delete(k) : n.add(k); this.piiSel.set(n); }
  piiAllShown() { const s = this.piiShown(); return s.length > 0 && s.every((r) => this.piiSel().has(r.key)); }
  piiClear() { this.piiSel.set(new Set()); }
  piiToggleAll() { this.piiSel.set(this.piiAllShown() ? new Set() : new Set(this.piiMatching().map((r) => r.key))); }
  /** Methods every selected column accepts (a bulk choice that some column cannot take is not offered). */
  bulkMethods(): string[] {
    const sel = (this.pii()?.rows ?? []).filter((r) => this.piiSel().has(r.key));
    return sel.length ? sel.map((r) => r.allowed).reduce((a, b) => a.filter((m) => b.includes(m))) : [];
  }
  piiChange(keys: string[], body: { pii?: boolean; category?: string; method?: string; mask?: PiiMask; source_encrypted?: boolean }) {
    this.run(this.http.patch<any>(`${this.api}/pii`, { keys, ...body }), (r) => {
      const upd = new Map<string, PiiRow>(r.data.rows.map((x: PiiRow) => [x.key, x]));
      this.pii.update((p) => p && { ...p, rows: p.rows.map((x) => upd.get(x.key) ?? x), summary: r.data.summary, approved: r.data.approved, key_problems: r.data.key_problems ?? p.key_problems });
      if (body.source_encrypted !== undefined) this.loadPii(); // `allowed` (method list), settings and key problems depend on it
    });
  }
  piiBulk(body: { pii?: boolean; method?: string; mask?: PiiMask; source_encrypted?: boolean }) {
    const keys = [...this.piiSel()];
    if (keys.length) this.piiChange(keys, body);
  }
  piiApprove(acceptUnprotected = false) {
    this.busy.set(true); this.error.set('');
    this.http.post<any>(`${this.api}/pii/approve`, { accept_unprotected: acceptUnprotected }).subscribe({
      next: (r) => { this.busy.set(false); this.piiKeyNote.set(!!r.data.key_created); this.loadPii(); this.pipeline.refresh(); },
      error: (e) => {
        this.busy.set(false);
        const n = e?.error?.unprotected;
        if (e?.status === 409 && n) {
          if (confirm(`${n} PII column(s) are set to "Keep as is" and will be copied unprotected. Approve anyway?`)) this.piiApprove(true);
        } else if (e?.status === 409 && e.error?.key_problems) this.pii.update((p) => p && { ...p, key_problems: e.error.key_problems });
        else this.error.set(e?.error?.error ?? e?.message ?? 'Request failed');
      },
    });
  }
  piiKeyNote = signal(false);

  // ── protection settings (keyed methods) and mask rules ──
  draft = {} as Record<PiiKeyed, KeyedDraft>;
  private piiDraftFrom(s?: Partial<Record<PiiKeyed, KeyedSettings>>) {
    if (s) this.draft = Object.fromEntries((Object.keys(s) as PiiKeyed[]).map((m) => [m, { ...s[m]!, key: '' }])) as Record<PiiKeyed, KeyedDraft>;
  }
  /** Keyed methods that at least one PII column uses: only these get a settings card. */
  piiKeyed = computed<PiiKeyed[]>(() => {
    const p = this.pii();
    const flagged = !!p?.rows.some((r) => r.source_encrypted);  // source-encrypted columns: show both ends' keys together
    return p?.settings ? (['hash', 'encrypt', 'source'] as PiiKeyed[]).filter((m) =>
      m === 'source' ? !!p.settings.source && flagged : flagged || p.rows.some((r) => r.pii && r.method === m)) : [];
  });
  piiProblems = computed(() => this.piiKeyed().length ? (this.pii()?.key_problems ?? []).filter((x) => this.piiKeyed().includes(x.method)) : []);
  piiAlgos(m: PiiKeyed): Record<string, string> {
    const o = this.pii()?.options;
    return (m === 'hash' ? o?.hash_algorithms : m === 'source' ? (o?.source?.algorithms ?? o?.encrypt_algorithms) : o?.encrypt_algorithms) ?? {};
  }
  /** The source key is only ever read, so 'generated' is never offered for it. */
  piiKeySources(m: PiiKeyed): Record<string, string> {
    const o = this.pii()?.options;
    return m === 'source' ? (o?.source?.key_sources ?? Object.fromEntries(Object.entries(o?.key_sources ?? {}).filter(([k]) => k !== 'generated'))) : (o?.key_sources ?? {});
  }
  piiTitle(m: PiiKeyed) { return m === 'hash' ? 'Hashing settings (destination key)' : m === 'source' ? 'Source decryption key' : 'Encryption settings (destination key)'; }
  piiAlgoLabel(m: string): string { const a = this.pii()?.settings?.[m as PiiKeyed]?.algorithm; return a ? (this.piiAlgos(m as PiiKeyed)[a] ?? a) : ''; }
  /** Required fields of the chosen key source are filled (an empty key is fine when one is already stored). */
  piiDraftOk(d: KeyedDraft, m?: PiiKeyed): boolean {
    switch (d.key_source) {
      case 'entered': return d.key ? d.key.trim().length >= (m === 'source' ? 43 : 12) : d.key_set;
      case 'env': return !!d.env?.trim();
      case 'file': return !!d.file?.trim();
      case 'azure-keyvault': return !!d.vault_url?.trim() && !!d.secret_name?.trim();
      default: return true;
    }
  }
  piiSaveSettings(m: PiiKeyed) {
    const d = this.draft[m];
    const body: Record<string, unknown> = { method: m, algorithm: d.algorithm, key_source: d.key_source };
    if (m === 'encrypt' && d.algorithm === 'aes-256-gcm') body['nonce'] = d.nonce;
    if (m === 'hash') body['per_column'] = !!d.per_column;
    if (d.key_source === 'env') body['env'] = d.env?.trim();
    if (d.key_source === 'file') body['file'] = d.file?.trim();
    if (d.key_source === 'azure-keyvault') { body['vault_url'] = d.vault_url?.trim(); body['secret_name'] = d.secret_name?.trim(); }
    if (d.key_source === 'entered' && d.key) body['key'] = d.key;
    this.run(this.http.put<any>(`${this.api}/pii/settings`, body), () => { d.key = ''; this.loadPii(); });
  }

  bulkMask: PiiMask = { keep_first: 0, keep_last: 4, char: '*', keep_separators: true, keep_domain: false };
  private maskNorm(m: PiiMask): PiiMask {
    const n = (v: unknown) => Math.min(20, Math.max(0, Math.trunc(Number(v)) || 0));
    return { ...m, keep_first: n(m.keep_first), keep_last: n(m.keep_last), char: String(m.char || '*').slice(0, 1) };
  }
  /** Edit one row's rule (saved at once) or, with r = null, the rule of the bulk bar. */
  maskEdit(r: PiiRow | null, patch: Partial<PiiMask>) {
    const m = this.maskNorm({ ...(r ? r.mask : this.bulkMask), ...patch });
    if (r) this.piiChange([r.key], { method: 'mask', mask: m }); else this.bulkMask = m;
  }
  maskPreset(r: PiiRow | null, sel: HTMLSelectElement) {
    const p = this.pii()?.options?.mask_presets?.[sel.value];
    sel.value = '';
    if (p) this.maskEdit(r, p.mask);
  }
  /** Same algorithm as the backend, to preview a rule on a sample value. */
  maskExample(m: PiiMask, s: string): string {
    const n = s.length, at = s.indexOf('@');
    if (n <= m.keep_first + m.keep_last) return m.char.repeat(n);
    return [...s].map((c, i) =>
      (m.keep_domain && at > 0 && i >= at) || i < m.keep_first || i >= n - m.keep_last || (m.keep_separators && /[^a-zA-Z0-9]/.test(c)) ? c : m.char).join('');
  }
  piiApplyBulk() { this.piiBulk({ method: this.bulkMethod, ...(this.bulkMethod === 'mask' ? { mask: this.bulkMask } : {}) }); }
  methodLabel(m: string) { return (this.pii()?.methods[m] ?? m).split(' (')[0]; }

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
