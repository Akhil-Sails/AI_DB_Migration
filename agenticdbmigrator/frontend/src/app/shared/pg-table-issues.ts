/** The part of a PostgreSQL table mapping that decides whether the copy can load the table. */
export interface MappedTable {
  status: string;
  dest_required_unmapped: string[];
  columns: { type_level: string; issues?: string[] }[];
}

const list = (names: string[]) => names.slice(0, 4).join(', ') + (names.length > 4 ? ', …' : '');

/**
 * Reasons this table is likely to fail loading, from its mapping alone (no data is read).
 * Empty for excluded tables and for tables that fit. Source columns that are merely left unmapped are not listed:
 * they are skipped by the copy and do not fail it.
 */
export function tableIssues(t: MappedTable): string[] {
  if (t.status === 'excluded') return [];
  const out: string[] = [];
  if (t.dest_required_unmapped.length) {
    out.push(`${t.dest_required_unmapped.length} required destination column(s) get no value: ${list(t.dest_required_unmapped)}`);
  }
  // Too-long text is cut by the copy and reported on the Load data tab, so it does not block approval.
  const cut = (c: { issues?: string[] }) => (c.issues ?? []).some((i) => i.startsWith('destination length') || i.startsWith('source is unbounded text'));
  const count = (level: string) => t.columns.filter((c) => c.type_level === level && !(level === 'lossy' && cut(c))).length;
  if (count('incompatible')) out.push(`${count('incompatible')} column(s) have incompatible types`);
  if (count('lossy')) out.push(`${count('lossy')} column(s) may lose data (too small or imprecise)`);
  return out;
}
