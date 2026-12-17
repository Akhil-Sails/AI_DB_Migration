import { ChangeDetectionStrategy, Component, computed, effect, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MappingFieldType } from '../../review.model';

export const FIELD_TYPE_OPTIONS = [
  'keyword',
  'text',
  'integer',
  'long',
  'double',
  'date',
  'boolean',
  'nested',
  'object',
] as const;

const EXPANDABLE_TYPES = new Set(['object', 'nested']);

interface FieldTreeNode {
  id: string;
  name: string;
  type: string;
  children: FieldTreeNode[];
  expanded: boolean;
}

export interface DisplayRow {
  node: FieldTreeNode;
  depth: number;
  path: string;
}

let _nodeSeq = 0;
function newId(): string {
  return `fn${++_nodeSeq}`;
}

function propsToTree(props: Record<string, MappingFieldType>): FieldTreeNode[] {
  return Object.entries(props).map(([name, def]) => {
    const children = def?.properties ? propsToTree(def.properties) : [];
    return {
      id: newId(),
      name,
      type: def?.type ?? 'keyword',
      children,
      expanded: children.length > 0,
    };
  });
}

function treeToProps(nodes: FieldTreeNode[]): Record<string, MappingFieldType> {
  const props: Record<string, MappingFieldType> = {};
  for (const node of nodes) {
    const field: MappingFieldType = { type: node.type };
    if (EXPANDABLE_TYPES.has(node.type) && node.children.length > 0) {
      field.properties = treeToProps(node.children);
    }
    props[node.name.trim()] = field;
  }
  return props;
}

function flattenVisible(nodes: FieldTreeNode[], depth = 0, parentPath = ''): DisplayRow[] {
  const rows: DisplayRow[] = [];
  for (const node of nodes) {
    const path = parentPath ? `${parentPath}.${node.id}` : node.id;
    rows.push({ node, depth, path });
    if (EXPANDABLE_TYPES.has(node.type) && node.expanded) {
      rows.push(...flattenVisible(node.children, depth + 1, path));
    }
  }
  return rows;
}

function mapNode(
  nodes: FieldTreeNode[],
  id: string,
  fn: (n: FieldTreeNode) => FieldTreeNode,
): FieldTreeNode[] {
  return nodes.map((n) =>
    n.id === id ? fn(n) : { ...n, children: mapNode(n.children, id, fn) },
  );
}

function filterNode(nodes: FieldTreeNode[], id: string): FieldTreeNode[] {
  return nodes
    .filter((n) => n.id !== id)
    .map((n) => ({ ...n, children: filterNode(n.children, id) }));
}

function appendChild(
  nodes: FieldTreeNode[],
  parentId: string,
  child: FieldTreeNode,
): FieldTreeNode[] {
  return nodes.map((n) => {
    if (n.id === parentId) {
      return { ...n, children: [...n.children, child], expanded: true };
    }
    return { ...n, children: appendChild(n.children, parentId, child) };
  });
}

function validateTree(nodes: FieldTreeNode[]): boolean {
  const names = nodes.map((n) => n.name.trim());
  if (names.some((n) => !n)) return false;
  if (new Set(names).size !== names.length) return false;
  return nodes.every((n) => validateTree(n.children));
}

@Component({
  selector: 'app-field-editor',
  templateUrl: './field-editor.component.html',
  styleUrl: './field-editor.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [FormsModule],
})
export class FieldEditorComponent {
  readonly properties = input.required<Record<string, MappingFieldType>>();

  readonly applyChanges = output<Record<string, MappingFieldType>>();
  readonly cancel = output<void>();

  readonly typeOptions = FIELD_TYPE_OPTIONS;

  private readonly tree = signal<FieldTreeNode[]>([]);
  readonly displayRows = computed(() => flattenVisible(this.tree()));

  readonly canApply = computed(() => {
    const nodes = this.tree();
    return nodes.length > 0 && validateTree(nodes);
  });

  constructor() {
    effect(() => {
      this.tree.set(propsToTree(this.properties()));
    });
  }

  isExpandable(type: string): boolean {
    return EXPANDABLE_TYPES.has(type);
  }

  addRoot(): void {
    this.tree.update((nodes) => [
      ...nodes,
      { id: newId(), name: '', type: 'keyword', children: [], expanded: false },
    ]);
  }

  addChildField(parentId: string): void {
    const child: FieldTreeNode = {
      id: newId(),
      name: '',
      type: 'keyword',
      children: [],
      expanded: false,
    };
    this.tree.update((nodes) => appendChild(nodes, parentId, child));
  }

  removeField(id: string): void {
    this.tree.update((nodes) => filterNode(nodes, id));
  }

  toggleExpand(id: string): void {
    this.tree.update((nodes) =>
      mapNode(nodes, id, (n) => ({ ...n, expanded: !n.expanded })),
    );
  }

  updateName(id: string, name: string): void {
    this.tree.update((nodes) => mapNode(nodes, id, (n) => ({ ...n, name })));
  }

  updateType(id: string, type: string): void {
    this.tree.update((nodes) => mapNode(nodes, id, (n) => ({ ...n, type })));
  }

  apply(): void {
    if (!this.canApply()) return;
    this.applyChanges.emit(treeToProps(this.tree()));
  }

  onCancel(): void {
    this.cancel.emit();
  }
}
