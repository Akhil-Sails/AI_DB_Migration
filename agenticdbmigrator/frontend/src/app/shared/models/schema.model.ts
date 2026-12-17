export interface SchemaNode {
  id: string;
  tableName: string;
  columns: SchemaColumn[];
  rowCount?: number;
  status?: string;
}

export interface SchemaColumn {
  name: string;
  type: string;
  nullable: boolean;
  isPrimaryKey: boolean;
  isForeignKey: boolean;
}

export interface SchemaLink {
  source: string;
  target: string;
  sourceColumn: string;
  targetColumn: string;
}

export interface SchemaGraph {
  nodes: SchemaNode[];
  links: SchemaLink[];
}
