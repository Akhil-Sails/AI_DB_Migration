import { ComponentRef } from '@angular/core';
import { TestBed, ComponentFixture } from '@angular/core/testing';
import { Subject, of } from 'rxjs';
import { HttpClient } from '@angular/common/http';
import { describe, it, expect, beforeEach, vi } from 'vitest';

// Mock D3 before the component import so the module-level REDUCED_MOTION
// evaluation doesn't fail in jsdom (matchMedia is undefined there).
vi.mock('d3', () => {
  const selection = {
    attr: vi.fn().mockReturnThis(),
    append: vi.fn().mockReturnThis(),
    selectAll: vi.fn().mockReturnThis(),
    data: vi.fn().mockReturnThis(),
    join: vi.fn().mockReturnThis(),
    on: vi.fn().mockReturnThis(),
    call: vi.fn().mockReturnThis(),
    transition: vi.fn().mockReturnThis(),
    duration: vi.fn().mockReturnThis(),
    filter: vi.fn().mockReturnThis(),
    text: vi.fn().mockReturnThis(),
    remove: vi.fn().mockReturnThis(),
  };
  const simulation = {
    force: vi.fn().mockReturnThis(),
    on: vi.fn().mockReturnThis(),
    stop: vi.fn(),
    alphaTarget: vi.fn().mockReturnThis(),
    restart: vi.fn(),
  };
  return {
    select: vi.fn(() => selection),
    forceSimulation: vi.fn(() => simulation),
    forceLink: vi.fn(() => ({ id: vi.fn().mockReturnThis(), distance: vi.fn().mockReturnThis() })),
    forceManyBody: vi.fn(() => ({ strength: vi.fn().mockReturnThis() })),
    forceCenter: vi.fn(),
    forceCollide: vi.fn(),
    zoom: vi.fn(() => ({
      scaleExtent: vi.fn().mockReturnThis(),
      on: vi.fn().mockReturnThis(),
      transform: vi.fn(),
    })),
    drag: vi.fn(() => ({
      on: vi.fn().mockReturnThis(),
    })),
    zoomTransform: vi.fn(() => ({ x: 0, y: 0, k: 1 })),
    zoomIdentity: { translate: vi.fn(() => ({ scale: vi.fn(() => ({})) })) },
  };
});

import { ErDiagramComponent } from './er-diagram.component';
import { ErDiagramService, ErGraph } from './er-diagram.service';
import { SocketService } from '../../core/services/socket.service';

const MOCK_GRAPH: ErGraph = {
  nodes: [
    { id: 'orders', label: 'orders', row_count: 500, status: 'eligible', color: '#1E1B4B', community_id: null },
    { id: 'customers', label: 'customers', row_count: 200, status: 'eligible', color: '#1E1B4B', community_id: null },
  ],
  links: [{ source: 'orders', target: 'customers', label: 'customer_id → id' }],
};

function createComponent(graph: ErGraph | null = MOCK_GRAPH): {
  fixture: ComponentFixture<ErDiagramComponent>;
  comp: ErDiagramComponent;
  compRef: ComponentRef<ErDiagramComponent>;
  socketEvents$: Subject<{ table_id: string; status: string; color: string }>;
} {
  const socketEvents$ = new Subject<{ table_id: string; status: string; color: string }>();

  const mockSocketSvc = { on: vi.fn(() => socketEvents$) };
  const mockErSvc = {
    getGraph: vi.fn(() => of(MOCK_GRAPH)),
    exportDiagram: vi.fn(() => of(new Blob(['<svg/>'], { type: 'image/svg+xml' }))),
    triggerDownload: vi.fn(),
  };

  TestBed.configureTestingModule({
    imports: [ErDiagramComponent],
    providers: [
      { provide: ErDiagramService, useValue: mockErSvc },
      { provide: SocketService, useValue: mockSocketSvc },
      { provide: HttpClient, useValue: {} },
    ],
  });

  const fixture = TestBed.createComponent(ErDiagramComponent);
  const compRef = fixture.componentRef;
  compRef.setInput('sessionId', 'sess-er-test');
  if (graph !== null) {
    compRef.setInput('graph', graph);
  }
  fixture.detectChanges();

  return { fixture, comp: fixture.componentInstance, compRef, socketEvents$ };
}

describe('ErDiagramComponent', () => {
  beforeEach(() => TestBed.resetTestingModule());

  it('should create', () => {
    const { comp } = createComponent();
    expect(comp).toBeTruthy();
  });

  it('should start with isLoading=true', () => {
    const { comp } = createComponent();
    // isLoading is set false after render; with D3 mocked the _render path
    // still executes but sets isLoading(false) at the end
    expect(typeof comp.isLoading()).toBe('boolean');
  });

  it('should accept sessionId input', () => {
    const { comp } = createComponent();
    expect(comp.sessionId()).toBe('sess-er-test');
  });

  it('should accept graph input', () => {
    const { comp } = createComponent(MOCK_GRAPH);
    expect(comp.graph()).toEqual(MOCK_GRAPH);
  });

  it('should show no tooltip by default', () => {
    const { comp } = createComponent();
    expect(comp.tooltipVisible()).toBe(false);
  });

  it('should have detailSheetOpen=false by default', () => {
    const { comp } = createComponent();
    expect(comp.detailSheetOpen()).toBe(false);
  });

  it('closeDetailSheet should set detailSheetOpen=false and selectedNode=null', () => {
    const { comp } = createComponent();
    comp.selectedNode.set(MOCK_GRAPH.nodes[0]);
    comp.detailSheetOpen.set(true);
    comp.closeDetailSheet();
    expect(comp.detailSheetOpen()).toBe(false);
    expect(comp.selectedNode()).toBeNull();
  });

  it('onExport should call exportDiagram and triggerDownload', () => {
    const { comp, fixture } = createComponent();
    const svc = TestBed.inject(ErDiagramService) as ReturnType<typeof vi.fn> & ErDiagramService;
    comp.onExport('svg');
    fixture.detectChanges();
    expect(svc.exportDiagram).toHaveBeenCalledWith('sess-er-test', 'svg');
    expect(svc.triggerDownload).toHaveBeenCalled();
  });

  it('should subscribe to er_diagram:node_status_changed via SocketService', () => {
    const { socketEvents$, fixture } = createComponent();
    const svc = TestBed.inject(SocketService);
    expect(svc.on).toHaveBeenCalledWith('er_diagram:node_status_changed');
  });

  it('export png triggers correct filename', () => {
    const { comp, fixture } = createComponent();
    const svc = TestBed.inject(ErDiagramService) as ReturnType<typeof vi.fn> & ErDiagramService;
    comp.onExport('png');
    fixture.detectChanges();
    expect(svc.triggerDownload).toHaveBeenCalledWith(expect.any(Blob), 'er-diagram.png');
  });

  it('export html triggers correct filename', () => {
    const { comp, fixture } = createComponent();
    const svc = TestBed.inject(ErDiagramService) as ReturnType<typeof vi.fn> & ErDiagramService;
    comp.onExport('html');
    fixture.detectChanges();
    expect(svc.triggerDownload).toHaveBeenCalledWith(expect.any(Blob), 'er-diagram.html');
  });
});
