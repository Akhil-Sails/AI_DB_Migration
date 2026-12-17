import { describe, it, expect } from 'vitest';
import { ErGraph, buildClusterGraph, expandCluster } from './er-diagram.service';

const GRAPH: ErGraph = {
  nodes: [
    { id: 'orders', label: 'orders', row_count: 500, status: 'eligible', color: '#1E1B4B', community_id: 1 },
    { id: 'order_items', label: 'order_items', row_count: 1000, status: 'eligible', color: '#1E1B4B', community_id: 1 },
    { id: 'customers', label: 'customers', row_count: 200, status: 'eligible', color: '#1E1B4B', community_id: 2 },
    { id: 'audit_log', label: 'audit_log', row_count: 50, status: 'eligible', color: '#1E1B4B', community_id: null },
  ],
  links: [
    { source: 'order_items', target: 'orders', label: 'order_id → id' },
    { source: 'orders', target: 'customers', label: 'customer_id → id' },
  ],
};

describe('buildClusterGraph', () => {
  it('returns the graph unchanged when no node has a community_id', () => {
    const ungrouped: ErGraph = {
      nodes: GRAPH.nodes.map((n) => ({ ...n, community_id: null })),
      links: GRAPH.links,
    };
    expect(buildClusterGraph(ungrouped)).toEqual(ungrouped);
  });

  it('collapses nodes sharing a community_id into a single cluster node', () => {
    const result = buildClusterGraph(GRAPH);
    const clusterIds = result.nodes.map((n) => n.id);
    expect(clusterIds).toContain('cluster-1');
    expect(clusterIds).toContain('cluster-2');
    // unclustered node passes through
    expect(clusterIds).toContain('audit_log');
  });

  it('sums row counts for clustered nodes', () => {
    const result = buildClusterGraph(GRAPH);
    const cluster1 = result.nodes.find((n) => n.id === 'cluster-1');
    expect(cluster1?.row_count).toBe(1500);
    expect(cluster1?.label).toContain('2 tables');
  });

  it('drops intra-cluster links and rolls up cross-cluster links', () => {
    const result = buildClusterGraph(GRAPH);
    // order_items -> orders is intra-cluster-1, dropped
    // orders -> customers becomes cluster-1 -> cluster-2
    expect(result.links).toEqual([{ source: 'cluster-1', target: 'cluster-2', label: '' }]);
  });
});

describe('expandCluster', () => {
  it('returns only the member nodes and their internal links for the given community', () => {
    const result = expandCluster(GRAPH, 1);
    expect(result.nodes.map((n) => n.id).sort()).toEqual(['order_items', 'orders']);
    expect(result.links).toEqual([{ source: 'order_items', target: 'orders', label: 'order_id → id' }]);
  });

  it('returns an empty graph for a community with no members', () => {
    const result = expandCluster(GRAPH, 99);
    expect(result.nodes).toEqual([]);
    expect(result.links).toEqual([]);
  });
});
