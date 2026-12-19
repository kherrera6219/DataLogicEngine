import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import KnowledgeGraphWorkspace from './KnowledgeGraphWorkspace';

const { graph, toast, cameraPosition, searchParams } = vi.hoisted(() => ({
  graph: vi.fn(),
  toast: vi.fn(),
  cameraPosition: vi.fn(),
  searchParams: { value: new URLSearchParams() },
}));

vi.mock('next/navigation', () => ({ useSearchParams: () => searchParams.value }));

vi.mock('next/dynamic', async () => {
  const ReactModule = await import('react');
  type FakeNode = { id: string; name: string };
  type FakeProps = {
    graphData: { nodes: FakeNode[]; links: unknown[] };
    onNodeClick: (node: FakeNode) => void;
    nodeColor: (node: FakeNode) => string;
    nodeVal: (node: FakeNode) => number;
    linkColor: () => string;
  };
  const FakeGraph = ReactModule.forwardRef<unknown, FakeProps>(function FakeGraph(props, ref) {
    ReactModule.useImperativeHandle(ref, () => ({
      cameraPosition,
      camera: () => ({ position: { x: 10, y: 10, z: 10 } }),
    }));
    return (
      <div data-testid="force-graph" data-links={props.graphData.links.length} data-link-color={props.linkColor()}>
        {props.graphData.nodes.map((node) => (
          <button
            key={node.id}
            type="button"
            data-color={props.nodeColor(node)}
            data-val={props.nodeVal(node)}
            onClick={() => props.onNodeClick(node)}
          >
            {`node ${node.name}`}
          </button>
        ))}
      </div>
    );
  });
  return { default: () => FakeGraph };
});

vi.mock('@/components/Dashboard/CommandBar', () => ({ CommandBar: () => <div>command bar</div> }));
vi.mock('@/components/Graph/AxisSelector', () => ({
  AxisSelector: ({ onChange }: { onChange: (axis: number) => void }) => (
    <button type="button" onClick={() => onChange(2)}>axis 2</button>
  ),
}));
vi.mock('@/components/ui/use-toast', () => ({ useToast: () => ({ toast }) }));
vi.mock('@/lib/api', () => ({ api: { knowledge: { graph } } }));
vi.mock('next/link', () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

const NODES = [
  {
    id: 'n1',
    name: 'Risk Register',
    pillar: 'Finance',
    val: 3,
    attributes: {
      compliance_status: 'validated',
      last_retrieval_trace_id: 'trace-1',
      ingestion_id: 'ing-1',
      a: 1, b: 2, c: 3, d: 4, e: 5, f: 6, g: null,
    },
  },
  { id: 'n2', name: 'Patient Record', pillar: 'Healthcare' },
  { id: 'n3', name: 'Unclassified' },
];
const LINKS = [{ source: 'n1', target: 'n2', edge_type: 'relates' }];

describe('KnowledgeGraphWorkspace', () => {
  beforeEach(() => {
    graph.mockReset();
    toast.mockReset();
    cameraPosition.mockReset();
    searchParams.value = new URLSearchParams();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('loads the graph, filters by search and pillar, and inspects a node', async () => {
    graph.mockResolvedValueOnce({ nodes: NODES, links: LINKS, source_revision: 'rev-abcdefghijklmnopqrstuvwxyz' });
    render(<KnowledgeGraphWorkspace />);

    expect(await screen.findByText('node Risk Register')).toBeInTheDocument();
    expect(screen.getByText('Connected')).toBeInTheDocument();
    expect(screen.getByTestId('force-graph')).toHaveAttribute('data-links', '1');
    expect(screen.getByText('node Risk Register')).toHaveAttribute('data-val', '3');

    fireEvent.change(screen.getByLabelText('Filter nodes in current view'), { target: { value: 'patient' } });
    expect(screen.queryByText('node Risk Register')).not.toBeInTheDocument();
    expect(screen.getByText('node Patient Record')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Filter nodes in current view'), { target: { value: '' } });

    fireEvent.click(screen.getByLabelText('Filter by Finance pillar'));
    expect(screen.getByLabelText('Filter by Finance pillar')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByText('node Patient Record')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('Filter by Finance pillar'));
    expect(screen.getByText('node Patient Record')).toBeInTheDocument();

    fireEvent.click(screen.getByText('node Risk Register'));
    expect(screen.getByText('Node Inspector')).toBeInTheDocument();
    expect(screen.getAllByText('validated').length).toBeGreaterThan(0);
    expect(cameraPosition).toHaveBeenCalled();
    expect(screen.getByRole('link', { name: 'View Last Answer Trace' })).toHaveAttribute('href', '/runs/view?id=trace-1');
    expect(screen.getByRole('link', { name: 'View Source Ingestion' })).toHaveAttribute('href', '/knowledge?tab=sources');

    expect(screen.queryByText('Not recorded')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Toggle all recorded metadata/ }));
    expect(screen.getByText('Not recorded')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Close inspector' }));
  });

  it('expands a node neighbourhood and merges new nodes', async () => {
    graph
      .mockResolvedValueOnce({ nodes: NODES.slice(0, 1), links: [] })
      .mockResolvedValueOnce({ nodes: [{ id: 'n9', name: 'Neighbour' }], links: [{ source: 'n1', target: 'n9' }], source_revision: 'rev-2' })
      .mockRejectedValueOnce(new Error('down'));
    render(<KnowledgeGraphWorkspace />);

    fireEvent.click(await screen.findByText('node Risk Register'));
    fireEvent.click(screen.getByRole('button', { name: /Expand one-hop/ }));

    expect(await screen.findByText('node Neighbour')).toBeInTheDocument();
    expect(graph).toHaveBeenLastCalledWith(undefined, { root: 'n1', depth: 1 });
    expect(screen.getByTestId('force-graph')).toHaveAttribute('data-links', '1');

    fireEvent.click(screen.getByRole('button', { name: /Expand one-hop/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('The selected node neighborhood could not be loaded.', 'error', 2500));
  });

  it('exports the selected node as JSON', async () => {
    graph.mockResolvedValueOnce({ nodes: NODES.slice(1, 2), links: [] });
    const createObjectURL = vi.fn(() => 'blob:node');
    const revokeObjectURL = vi.fn();
    Object.assign(URL, { createObjectURL, revokeObjectURL });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    render(<KnowledgeGraphWorkspace />);

    fireEvent.click(await screen.findByText('node Patient Record'));
    expect(screen.getByText('No compliance or validation result was returned for this node.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Export node metadata as JSON' }));

    expect(createObjectURL).toHaveBeenCalled();
    expect(click).toHaveBeenCalled();
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:node');
  });

  it('reports an unavailable graph service and an empty axis', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    graph.mockRejectedValueOnce(new Error('offline'));
    const view = render(<KnowledgeGraphWorkspace />);
    expect(await screen.findByText('Graph service unavailable.')).toBeInTheDocument();
    expect(toast).toHaveBeenCalledWith('Failed to load production graph data.', 'error', 3000);
    view.unmount();

    graph.mockResolvedValueOnce({ nodes: [], links: [] });
    render(<KnowledgeGraphWorkspace />);
    expect(await screen.findByText('This axis has no graph nodes in the current revision.')).toBeInTheDocument();
    expect(screen.getByText('No pillar metadata is available for this axis.')).toBeInTheDocument();
  });

  it('starts filtered by a search passed in the URL and reloads on axis change', async () => {
    searchParams.value = new URLSearchParams('search=risk');
    graph.mockResolvedValue({ nodes: NODES, links: LINKS });
    render(<KnowledgeGraphWorkspace />);

    expect(await screen.findByText('node Risk Register')).toBeInTheDocument();
    expect(screen.queryByText('node Patient Record')).not.toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'axis 2' }));
    });
    expect(graph).toHaveBeenLastCalledWith(2);
  });

  it('drives the camera, panels and toggles', async () => {
    graph.mockResolvedValueOnce({ nodes: NODES, links: LINKS });
    const requestFullscreen = vi.fn(async () => undefined);
    Object.defineProperty(HTMLElement.prototype, 'requestFullscreen', { configurable: true, value: requestFullscreen });
    render(<KnowledgeGraphWorkspace />);
    await screen.findByText('node Risk Register');

    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    fireEvent.click(screen.getByRole('button', { name: 'Zoom out' }));
    fireEvent.click(screen.getByRole('button', { name: 'Reset camera view to center' }));
    expect(cameraPosition).toHaveBeenCalledTimes(3);

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Toggle fullscreen' }));
    });
    expect(requestFullscreen).toHaveBeenCalled();

    fireEvent.click(screen.getByRole('switch', { name: 'Toggle node labels' }));
    fireEvent.click(screen.getByRole('switch', { name: 'Toggle physics simulation' }));
    fireEvent.click(screen.getByRole('button', { name: 'Collapse filters' }));
    expect(screen.getByRole('button', { name: 'Expand filters' })).toHaveAttribute('aria-expanded', 'false');
  });
});
