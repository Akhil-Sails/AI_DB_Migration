import {
  AfterViewInit,
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  OnDestroy,
  ViewChild,
  effect,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import * as d3 from 'd3';
import {
  CLUSTER_VIEW_THRESHOLD,
  ErDiagramService,
  ErGraph,
  ErNode,
  ExportFormat,
  ImpliedRelationship,
  buildClusterGraph,
  expandCluster,
} from './er-diagram.service';
import { SocketService } from '../../core/services/socket.service';

interface D3Node extends ErNode, d3.SimulationNodeDatum {}
interface D3Link extends d3.SimulationLinkDatum<D3Node> {
  label: string;
  isImplied?: boolean;
  conflict?: string;
  confidence_tier?: string;
}

const REDUCED_MOTION =
  typeof window !== 'undefined' &&
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

const TRANSITION_MS = REDUCED_MOTION ? 0 : 300;

// Rectangular node dimensions
const NODE_W = 180;
const NODE_H = 52;
const NODE_RX = 7;
const ARROW_OFFSET = 6;

function truncateLabel(label: string, max = 22): string {
  return label.length > max ? label.slice(0, max - 1) + '…' : label;
}

/**
 * All nodes share a clean white card. Status is communicated via the
 * left accent bar colour and the border colour — no tinted backgrounds.
 */
function nodeStyle(status: string): { stroke: string; dot: string } {
  switch ((status ?? '').toLowerCase()) {
    case 'migrated':  return { stroke: '#16A34A', dot: '#16A34A' };
    case 'migrating': return { stroke: '#6366F1', dot: '#6366F1' };
    case 'flagged':   return { stroke: '#D97706', dot: '#D97706' };
    case 'eligible':  return { stroke: '#64748B', dot: '#64748B' };
    default:          return { stroke: '#CBD5E1', dot: '#94A3B8' };
  }
}

/** Returns the point on the boundary of a rect(hw×hh) centered at (fx,fy), in the direction of (tx,ty). */
function edgePt(
  fx: number, fy: number,
  tx: number, ty: number,
  hw: number, hh: number,
  extraGap = 0,
): [number, number] {
  const dx = tx - fx, dy = ty - fy;
  const len = Math.hypot(dx, dy) || 1;
  const nx = dx / len, ny = dy / len;
  const sx = Math.abs(nx) > 1e-9 ? (hw + extraGap) / Math.abs(nx) : Infinity;
  const sy = Math.abs(ny) > 1e-9 ? (hh + extraGap) / Math.abs(ny) : Infinity;
  const s = Math.min(sx, sy);
  return [fx + nx * s, fy + ny * s];
}

@Component({
  selector: 'app-er-diagram',
  templateUrl: './er-diagram.component.html',
  styleUrl: './er-diagram.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [DecimalPipe],
})
export class ErDiagramComponent implements AfterViewInit, OnDestroy {
  @ViewChild('svgContainer') private svgRef!: ElementRef<SVGElement>;

  @ViewChild('sheetClose') private set sheetCloseRef(ref: ElementRef<HTMLElement> | undefined) {
    ref?.nativeElement.focus();
  }

  readonly sessionId = input.required<string>();
  readonly graph = input<ErGraph | null>(null);
  readonly impliedEdges = input<ImpliedRelationship[]>([]);

  readonly isLoading = signal(true);
  // Becomes true once _initSvg() has run (i.e. after ngAfterViewInit). Used by
  // the constructor effect to guard against rendering before the SVG is ready.
  private readonly _svgReady = signal(false);

  /** 'schema' shows FKs, 'implied' shows AI, 'both' shows all. */
  readonly layerMode = signal<'schema' | 'implied' | 'both'>('both');

  readonly impliedEdgeClicked = output<ImpliedRelationship>();

  readonly tooltipVisible = signal(false);
  readonly tooltipX = signal(0);
  readonly tooltipY = signal(0);
  readonly tooltipNode = signal<ErNode | null>(null);

  readonly selectedNode = signal<ErNode | null>(null);
  readonly detailSheetOpen = signal(false);

  /** 'cluster' shows one node per Louvain community; 'full' shows every table. */
  readonly viewMode = signal<'full' | 'cluster'>('full');
  readonly expandedClusterId = signal<number | null>(null);

  private svc = inject(ErDiagramService);
  private socketSvc = inject(SocketService);
  private destroyRef = inject(DestroyRef);

  private svg!: d3.Selection<SVGGElement, unknown, null, undefined>;
  private zoom!: d3.ZoomBehavior<SVGElement, unknown>;
  private simulation!: d3.Simulation<D3Node, D3Link>;
  private nodeMap = new Map<string, D3Node>();
  private lastFocusedTrigger: SVGGElement | null = null;
  /** Prevents zoomToFit from firing again when the user drags a node (which restarts the sim). */
  private _autoFitDone = false;

  constructor() {
    // Re-render whenever the graph input resolves (async) or changes, or when the
    // implied edges / layer toggle change. Reading those signals here registers
    // them as effect dependencies. The SVG guard ensures we never render before
    // ngAfterViewInit has run.
    effect(() => {
      const g = this.graph();
      this.impliedEdges();
      this.layerMode();
      if (!g || !this._svgReady()) return;
      this.viewMode.set(this._defaultViewMode(g));
      this._renderGraph(this.viewMode() === 'cluster' ? buildClusterGraph(g) : g);
    });
  }

  ngAfterViewInit(): void {
    this._initSvg(); // sets _svgReady = true, which fires the effect above
    this._listenSocketEvents();
  }

  ngOnDestroy(): void {
    this.simulation?.stop();
  }

  onExport(format: ExportFormat): void {
    const filename = `er-diagram.${format}`;
    this.svc.exportDiagram(this.sessionId(), format)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((blob) => this.svc.triggerDownload(blob, filename));
  }

  closeDetailSheet(): void {
    this.detailSheetOpen.set(false);
    this.selectedNode.set(null);
    this.lastFocusedTrigger?.focus();
    this.lastFocusedTrigger = null;
  }

  /** Return from a drilled-into cluster back to the cluster overview. */
  collapseToClusterView(): void {
    const full = this.graph();
    if (!full) return;
    this.expandedClusterId.set(null);
    this.viewMode.set('cluster');
    this._renderGraph(buildClusterGraph(full));
  }

  zoomToFit(): void {
    const el = this.svgRef?.nativeElement;
    const g = this.svg?.node();
    if (!g || !el) return;
    const box = g.getBBox();
    if (box.width < 1 || box.height < 1) return;
    // Use the SVG's rendered dimensions from the viewBox (set at init time).
    const vb = el.getAttribute('viewBox')?.split(' ').map(Number) ?? [];
    const cw = (vb[2] ?? el.clientWidth) || 800;
    const ch = (vb[3] ?? el.clientHeight) || 600;
    const pad = 60;
    // Cap at 0.85: never zoom in — only zoom out to show all nodes.
    const scale = Math.min((cw - pad) / box.width, (ch - pad) / box.height, 0.85);
    const tx = (cw - scale * (2 * box.x + box.width)) / 2;
    const ty = (ch - scale * (2 * box.y + box.height)) / 2;
    d3.select(el)
      .transition().duration(500)
      .call(this.zoom.transform, d3.zoomIdentity.translate(tx, ty).scale(scale));
  }

  private _defaultViewMode(graph: ErGraph): 'full' | 'cluster' {
    const hasClusters = graph.nodes.some((n) => n.community_id !== null);
    return graph.nodes.length > CLUSTER_VIEW_THRESHOLD && hasClusters ? 'cluster' : 'full';
  }

  private _expandCluster(communityId: number): void {
    const full = this.graph();
    if (!full) return;
    this.expandedClusterId.set(communityId);
    this.viewMode.set('full');
    this._renderGraph(expandCluster(full, communityId));
  }

  private _initSvg(): void {
    const el = this.svgRef.nativeElement;
    // Clamp so viewBox is never degenerate (e.g. during SSR or before paint).
    const width  = Math.max(el.clientWidth  || 0, 400);
    const height = Math.max(el.clientHeight || 0, 300);

    const root = d3.select(el);
    root.attr('viewBox', `0 0 ${width} ${height}`);

    this.zoom = d3.zoom<SVGElement, unknown>()
      .scaleExtent([0.05, 10])
      .on('zoom', (event) => this.svg.attr('transform', event.transform));

    root.call(this.zoom);
    this.svg = root.append('g');

    el.setAttribute('tabindex', '0');
    el.addEventListener('keydown', (e) => this._onKeydown(e));

    this._svgReady.set(true);
  }

  private _renderGraph(graph: ErGraph): void {
    if (!this.svgRef || !this.svg) return;
    this.simulation?.stop();
    this.svg.selectAll('*').remove();
    this.nodeMap.clear();
    this._autoFitDone = false;

    const el = this.svgRef.nativeElement;
    const root = d3.select(el);
    // Read viewBox dimensions (set at init, guaranteed ≥ 400×300).
    const vb = (el.getAttribute('viewBox') ?? '0 0 800 600').split(' ').map(Number);
    const width  = vb[2] || 800;
    const height = vb[3] || 600;

    const nodes: D3Node[] = graph.nodes.map((n) => ({ ...n }));
    let links: D3Link[] = graph.links.map((l) => ({
      source: l.source,
      target: l.target,
      label: l.label,
      isImplied: l.isImplied,
      conflict: l.conflict,
      confidence_tier: l.confidence_tier
    }));

    const nodeSet = new Set(nodes.map(n => n.id));
    for (const rel of this.impliedEdges()) {
      if (nodeSet.has(rel.from_table) && nodeSet.has(rel.to_table)) {
        links.push({
          source: rel.from_table,
          target: rel.to_table,
          label: rel.join_col,
          isImplied: true,
          conflict: rel.conflict || undefined,
          confidence_tier: rel.confidence_tier
        });
      }
    }

    const currentLayer = this.layerMode();
    links = links.filter(l => {
      if (l.conflict) return true;
      if (currentLayer === 'schema') return !l.isImplied;
      if (currentLayer === 'implied') return l.isImplied;
      return true;
    });

    nodes.forEach((n) => this.nodeMap.set(n.id, n));

    // ── Defs: arrowhead markers + drop-shadow filter ──────────────
    root.select('defs.er-markers').remove();
    const defs = root.insert('defs', ':first-child').attr('class', 'er-markers');

    // Node card drop-shadow (gives elevation, avoids thick stroke on white bg)
    const filt = defs.append('filter')
      .attr('id', 'er-node-shadow')
      .attr('x', '-10%').attr('y', '-15%')
      .attr('width', '120%').attr('height', '140%');
    filt.append('feDropShadow')
      .attr('dx', 0).attr('dy', 2)
      .attr('stdDeviation', 3)
      .attr('flood-color', 'rgba(15,23,42,0.12)');

    const addMarker = (id: string, color: string) =>
      defs.append('marker')
        .attr('id', id)
        .attr('viewBox', '0 -5 10 10')
        .attr('refX', 9).attr('refY', 0)
        .attr('markerWidth', 6).attr('markerHeight', 6)
        .attr('orient', 'auto')
        .append('path')
        .attr('d', 'M0,-5L10,0L0,5Z')
        .attr('fill', color);

    addMarker('arrow-schema',         '#64748B');
    addMarker('arrow-implied-high',   '#16A34A');
    addMarker('arrow-implied-medium', '#D97706');
    addMarker('arrow-implied-low',    '#DC2626');
    addMarker('arrow-conflict',       '#DC2626');

    // ── Force simulation ──────────────────────────────────────────
    this.simulation = d3
      .forceSimulation<D3Node>(nodes)
      .force('link', d3.forceLink<D3Node, D3Link>(links).id((d) => d.id).distance(260))
      .force('charge', d3.forceManyBody<D3Node>().strength(-900))
      .force('center', d3.forceCenter(width / 2, height / 2))
      .force('collide', d3.forceCollide<D3Node>(100))
      .alphaDecay(0.028);

    // ── Links ─────────────────────────────────────────────────────
    const linkGroup = this.svg.append('g').attr('class', 'links');

    const link = linkGroup
      .selectAll<SVGPathElement, D3Link>('path.er-link')
      .data(links)
      .join('path')
      .attr('class', (d) => {
        let cls = 'er-link';
        if (d.conflict) cls += ' er-link--conflict';
        else if (d.isImplied) {
          cls += ' er-link--implied';
          const tier = (d.confidence_tier ?? '').toLowerCase();
          if (tier === 'high') cls += ' er-link--implied-high';
          else if (tier === 'medium') cls += ' er-link--implied-medium';
          else cls += ' er-link--implied-low';
        }
        return cls;
      })
      .attr('fill', 'none')
      .attr('marker-end', (d) => {
        if (d.conflict) return 'url(#arrow-conflict)';
        if (d.isImplied) {
          const tier = (d.confidence_tier ?? '').toLowerCase();
          if (tier === 'high') return 'url(#arrow-implied-high)';
          if (tier === 'medium') return 'url(#arrow-implied-medium)';
          return 'url(#arrow-implied-low)';
        }
        return 'url(#arrow-schema)';
      })
      .on('click', (event, d) => {
        if (d.isImplied || d.conflict) {
          const sourceId = typeof d.source === 'object' ? (d.source as D3Node).id : String(d.source);
          const targetId = typeof d.target === 'object' ? (d.target as D3Node).id : String(d.target);
          const rel = this.impliedEdges().find(
            r => r.from_table === sourceId && r.to_table === targetId && r.join_col === d.label
          );
          if (rel) this.impliedEdgeClicked.emit(rel);
        }
      });

    // FK column name label at link midpoint
    const linkLabel = linkGroup
      .selectAll<SVGTextElement, D3Link>('text.er-link-label')
      .data(links.filter(l => !!l.label))
      .join('text')
      .attr('class', 'er-link-label')
      .attr('text-anchor', 'middle')
      .text((d) => truncateLabel(d.label, 14));

    // ── Nodes ─────────────────────────────────────────────────────
    const nodeGroup = this.svg
      .append('g')
      .attr('class', 'nodes')
      .selectAll<SVGGElement, D3Node>('g')
      .data(nodes)
      .join(
        enter => enter.append('g')
          .attr('opacity', 0)
          .call(e => e.transition().duration(TRANSITION_MS * 2).delay((_, i) => i * 40).attr('opacity', 1)),
        update => update,
        exit => exit.remove()
      )
      .attr('class', 'er-node')
      .attr('tabindex', '0')
      .attr('role', 'img')
      .attr('aria-label', (d) => `${d.label}: ${d.status}, ${d.row_count} rows`)
      .call(
        d3.drag<SVGGElement, D3Node>()
          .on('start', (event, d) => {
            if (!event.active) this.simulation.alphaTarget(0.3).restart();
            d.fx = d.x;
            d.fy = d.y;
          })
          .on('drag', (event, d) => {
            d.fx = event.x;
            d.fy = event.y;
          })
          .on('end', (event, d) => {
            if (!event.active) this.simulation.alphaTarget(0);
            d.fx = null;
            d.fy = null;
          }),
      );

    // Node background card — white fill, status-coloured 1.5px border, drop shadow
    nodeGroup
      .append('rect')
      .attr('class', 'er-node__card')
      .attr('width', NODE_W)
      .attr('height', NODE_H)
      .attr('x', -NODE_W / 2)
      .attr('y', -NODE_H / 2)
      .attr('rx', NODE_RX)
      .attr('fill', '#FFFFFF')
      .attr('stroke', (d) => nodeStyle(d.status).stroke)
      .attr('stroke-width', 1.5)
      .attr('filter', 'url(#er-node-shadow)')
      .on('mouseover', (event, d) => {
        this.tooltipNode.set(d);
        this.tooltipX.set(event.pageX + 14);
        this.tooltipY.set(event.pageY - 10);
        this.tooltipVisible.set(true);
      })
      .on('mouseout', () => this.tooltipVisible.set(false))
      .on('click', (event, d) => {
        if (d.id.startsWith('cluster-') && d.community_id != null) {
          this._expandCluster(d.community_id);
          return;
        }
        this.lastFocusedTrigger = event.currentTarget.parentNode as SVGGElement;
        this.selectedNode.set(d);
        this.detailSheetOpen.set(true);
      });

    // Left accent bar — 4px status-coloured strip, clipped within rounded corners
    nodeGroup
      .append('rect')
      .attr('class', 'er-node__accent')
      .attr('width', 4)
      .attr('height', NODE_H - 6)
      .attr('x', -NODE_W / 2 + 2)
      .attr('y', -NODE_H / 2 + 3)
      .attr('rx', 2)
      .attr('fill', (d) => nodeStyle(d.status).dot)
      .attr('pointer-events', 'none');

    // Table name (primary label) — centred slightly right of accent bar
    nodeGroup
      .append('text')
      .attr('class', 'er-node__label')
      .attr('text-anchor', 'middle')
      .attr('x', 6)
      .attr('y', -7)
      .text((d) => truncateLabel(d.label));

    // Row count (secondary label)
    nodeGroup
      .append('text')
      .attr('class', 'er-node__sublabel')
      .attr('text-anchor', 'middle')
      .attr('x', 6)
      .attr('y', 10)
      .text((d) => d.row_count != null ? `${(d.row_count as number).toLocaleString()} rows` : '');

    nodeGroup.on('keydown', (event: KeyboardEvent, d) => {
      if (event.key === 'Enter') {
        if (d.id.startsWith('cluster-') && d.community_id != null) {
          this._expandCluster(d.community_id);
          return;
        }
        this.lastFocusedTrigger = event.currentTarget as SVGGElement;
        this.selectedNode.set(d);
        this.detailSheetOpen.set(true);
      }
    });

    // ── Tick handler ──────────────────────────────────────────────
    const hw = NODE_W / 2;
    const hh = NODE_H / 2;

    this.simulation.on('tick', () => {
      link.attr('d', (d) => {
        const s = d.source as D3Node;
        const t = d.target as D3Node;
        const sx = s.x ?? 0, sy = s.y ?? 0;
        const tx = t.x ?? 0, ty = t.y ?? 0;
        const [x1, y1] = edgePt(sx, sy, tx, ty, hw, hh);
        const [x2, y2] = edgePt(tx, ty, sx, sy, hw, hh, ARROW_OFFSET);
        return `M${x1},${y1}L${x2},${y2}`;
      });

      linkLabel
        .attr('x', (d) => {
          const s = d.source as D3Node;
          const t = d.target as D3Node;
          return ((s.x ?? 0) + (t.x ?? 0)) / 2;
        })
        .attr('y', (d) => {
          const s = d.source as D3Node;
          const t = d.target as D3Node;
          return ((s.y ?? 0) + (t.y ?? 0)) / 2 - 6;
        });

      nodeGroup.attr('transform', (d) => `translate(${d.x ?? 0},${d.y ?? 0})`);
    });

    // Only auto-fit once per render; dragging restarts sim but shouldn't re-fit.
    this.simulation.on('end', () => {
      if (!this._autoFitDone) {
        this._autoFitDone = true;
        this.zoomToFit();
      }
    });
    this.isLoading.set(false);
  }

  private _updateNodeColor(tableId: string, newColor: string, status?: string): void {
    const node = this.nodeMap.get(tableId);
    if (!node) return;
    if (status) node.status = status;
    const style = nodeStyle(node.status);
    this.svg
      .selectAll<SVGGElement, D3Node>('.er-node')
      .filter((d) => d.id === tableId)
      .each(function() {
        const g = d3.select(this);
        // Card border
        g.select<SVGRectElement>('.er-node__card')
          .transition().duration(TRANSITION_MS)
          .attr('stroke', style.stroke);
        // Accent bar
        g.select<SVGRectElement>('.er-node__accent')
          .transition().duration(TRANSITION_MS)
          .attr('fill', style.dot);
      });
    node.color = newColor;
  }

  private _listenSocketEvents(): void {
    this.socketSvc.on<{ table_name: string; status: string; color: string }>(
      'er_diagram:node_status_changed',
    )
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe(({ table_name, status, color }) => {
        this._updateNodeColor(table_name, color, status);
      });
  }

  private _onKeydown(event: KeyboardEvent): void {
    const STEP = 40;
    const currentTransform = d3.zoomTransform(this.svgRef.nativeElement);
    let { x, y } = currentTransform;
    switch (event.key) {
      case 'ArrowLeft':  x += STEP; break;
      case 'ArrowRight': x -= STEP; break;
      case 'ArrowUp':    y += STEP; break;
      case 'ArrowDown':  y -= STEP; break;
      default: return;
    }
    event.preventDefault();
    d3.select(this.svgRef.nativeElement)
      .transition().duration(TRANSITION_MS)
      .call(
        this.zoom.transform,
        d3.zoomIdentity.translate(x, y).scale(currentTransform.k),
      );
  }
}
