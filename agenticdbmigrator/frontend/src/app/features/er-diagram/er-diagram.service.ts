import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';
import { environment } from '../../../environments/environment';

export interface ErNode {
  id: string;
  label: string;
  row_count: number;
  status: string;
  color: string;
  community_id: number | null;
}

export interface ErLink {
  source: string;
  target: string;
  label: string;
  isImplied?: boolean;
  conflict?: string;
  confidence_tier?: string;
}

export interface ImpliedRelationship {
  id: string;
  from_table: string;
  to_table: string;
  join_col: string;
  cardinality: string;
  confidence_tier: string;
  weighted_score: number;
  conflict: string | null;
  recommended_cardinality: string | null;
  status: string;
  signals_json: string;
}

export interface ErGraph {
  nodes: ErNode[];
  links: ErLink[];
}

export type ExportFormat = 'svg' | 'png' | 'html';

/** Tables threshold above which the cluster-collapsed view is the default. */
export const CLUSTER_VIEW_THRESHOLD = 40;

/**
 * Collapse a full ER graph into one node per Louvain `community_id`.
 *
 * Nodes with a `community_id` of `null` (clustering not yet run — pre Epic 5)
 * pass through unchanged. Links between two members of the same cluster are
 * dropped; links crossing clusters are rolled up into a single cluster-to-cluster
 * link.
 */
export function buildClusterGraph(graph: ErGraph): ErGraph {
  const clustered = graph.nodes.filter((n) => n.community_id !== null);
  if (clustered.length === 0) {
    return graph;
  }

  const clusterIdFor = (nodeId: string): string | null => {
    const node = graph.nodes.find((n) => n.id === nodeId);
    return node?.community_id != null ? `cluster-${node.community_id}` : null;
  };

  const clusterNodes = new Map<string, ErNode>();
  for (const node of clustered) {
    const clusterId = `cluster-${node.community_id}`;
    const existing = clusterNodes.get(clusterId);
    if (existing) {
      existing.row_count += node.row_count;
      (existing as ErNode & { member_ids: string[] }).member_ids.push(node.id);
    } else {
      clusterNodes.set(clusterId, {
        id: clusterId,
        label: `Cluster ${node.community_id} (1 table)`,
        row_count: node.row_count,
        status: node.status,
        color: node.color,
        community_id: node.community_id,
        member_ids: [node.id],
      } as ErNode & { member_ids: string[] });
    }
  }
  for (const cluster of clusterNodes.values()) {
    const memberCount = (cluster as ErNode & { member_ids: string[] }).member_ids.length;
    cluster.label = `Cluster ${cluster.community_id} (${memberCount} table${memberCount === 1 ? '' : 's'})`;
  }

  const unclusteredNodes = graph.nodes.filter((n) => n.community_id === null);

  const linkKeys = new Set<string>();
  const links: ErLink[] = [];
  for (const link of graph.links) {
    const sourceCluster = clusterIdFor(link.source) ?? link.source;
    const targetCluster = clusterIdFor(link.target) ?? link.target;
    if (sourceCluster === targetCluster) {
      continue; // intra-cluster link — collapsed away
    }
    const key = `${sourceCluster}->${targetCluster}`;
    if (linkKeys.has(key)) {
      continue;
    }
    linkKeys.add(key);
    links.push({ source: sourceCluster, target: targetCluster, label: '' });
  }

  return {
    nodes: [...clusterNodes.values(), ...unclusteredNodes],
    links,
  };
}

/**
 * Expand a single cluster back into its member nodes/links, scoped to that
 * cluster (i.e. the subgraph used when a user drills into a cluster node).
 */
export function expandCluster(graph: ErGraph, communityId: number): ErGraph {
  const memberIds = new Set(
    graph.nodes.filter((n) => n.community_id === communityId).map((n) => n.id),
  );
  return {
    nodes: graph.nodes.filter((n) => memberIds.has(n.id)),
    links: graph.links.filter((l) => memberIds.has(l.source) && memberIds.has(l.target)),
  };
}

@Injectable({ providedIn: 'root' })
export class ErDiagramService {
  private http = inject(HttpClient);
  private base = environment.apiUrl;

  /** Full, ungrouped ER diagram graph. */
  getFullView(sessionId: string): Observable<ErGraph> {
    return this.getGraph(sessionId);
  }

  /**
   * Cluster-collapsed ER diagram graph: one node per Louvain `community_id`.
   * Falls back to the full graph if `community_id` is null on every node
   * (clustering not yet run — pre Epic 5).
   */
  getClusterView(sessionId: string): Observable<ErGraph> {
    return this.getGraph(sessionId).pipe(map((graph) => buildClusterGraph(graph)));
  }

  getGraph(sessionId: string): Observable<ErGraph> {
    return this.http
      .get<{ data: ErGraph }>(`${this.base}/api/schema/er-diagram`, { params: { session_id: sessionId } })
      .pipe(map((r) => r.data));
  }

  exportDiagram(sessionId: string, format: ExportFormat): Observable<Blob> {
    return this.http.get(
      `${this.base}/api/schema/er-diagram/export`,
      {
        params: { session_id: sessionId, format },
        responseType: 'blob',
      },
    );
  }

  triggerDownload(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }
}
