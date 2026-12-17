import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';

export interface MappingDiffField {
  type: string;
  properties?: Record<string, MappingDiffField>;
}

export type MappingDiffRowKind = 'created' | 'removed' | 'updated' | 'unchanged';

export interface MappingDiffRow {
  name: string;
  kind: MappingDiffRowKind;
  oldType?: string;
  newType?: string;
  depth: number;
}

function flattenDiffFields(
  props: Record<string, MappingDiffField>,
  depth = 0,
  parentPath = '',
): Array<{ path: string; name: string; type: string; depth: number }> {
  const rows: Array<{ path: string; name: string; type: string; depth: number }> = [];
  for (const [name, def] of Object.entries(props)) {
    const path = parentPath ? `${parentPath}.${name}` : name;
    rows.push({ path, name, type: def?.type ?? 'object', depth });
    if (def?.properties) {
      rows.push(...flattenDiffFields(def.properties, depth + 1, path));
    }
  }
  return rows;
}

@Component({
  selector: 'app-mapping-diff',
  templateUrl: './mapping-diff.component.html',
  styleUrl: './mapping-diff.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
})
export class MappingDiffComponent {
  readonly previousProperties = input<Record<string, MappingDiffField> | null>(null);
  readonly currentProperties = input.required<Record<string, MappingDiffField>>();
  readonly versionNumber = input<number>(1);
  readonly createdAt = input<string>('');

  readonly viewMode = signal<'diff' | 'full'>('diff');

  readonly diffRows = computed<MappingDiffRow[]>(() => {
    const previous = this.previousProperties() ?? {};
    const current = this.currentProperties();

    const flatPrev = new Map(
      flattenDiffFields(previous).map((f) => [f.path, f]),
    );
    const flatCurr = new Map(
      flattenDiffFields(current).map((f) => [f.path, f]),
    );

    const allPaths = new Set([...flatPrev.keys(), ...flatCurr.keys()]);

    return [...allPaths].sort().map((path) => {
      const prev = flatPrev.get(path);
      const curr = flatCurr.get(path);
      const depth = curr?.depth ?? prev?.depth ?? 0;
      const name = curr?.name ?? prev?.name ?? path;

      if (!prev) {
        return { name, kind: 'created', newType: curr!.type, depth } satisfies MappingDiffRow;
      }
      if (!curr) {
        return { name, kind: 'removed', oldType: prev.type, depth } satisfies MappingDiffRow;
      }
      if (prev.type !== curr.type) {
        return { name, kind: 'updated', oldType: prev.type, newType: curr.type, depth } satisfies MappingDiffRow;
      }
      return { name, kind: 'unchanged', oldType: prev.type, newType: curr.type, depth } satisfies MappingDiffRow;
    });
  });

  readonly fullFields = computed(() => flattenDiffFields(this.currentProperties()));

  toggleViewMode(): void {
    this.viewMode.update((mode) => (mode === 'diff' ? 'full' : 'diff'));
  }
}
