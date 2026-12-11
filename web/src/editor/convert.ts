import type { Edge } from '@xyflow/react';
import type { DiagramData, DiagramType } from '../api/types';
import type { BoxNode } from './BoxNode';

interface FlowData {
  nodes: BoxNode[];
  edges: Edge[];
}

export const MAX_DATA_BYTES = 2 * 1024 * 1024;

export function nodeTypeFor(diagramType: DiagramType): string {
  return diagramType === 'ERD' ? 'erdTable' : 'umlClass';
}

export function newId(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

function fields(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

// An id must identify one entry for React Flow to edit or delete it unambiguously.
function uniquelyIdentified(items: unknown[]) {
  const byId = new Map<string, Record<string, unknown> | null>();
  for (const item of items) {
    const raw = fields(item);
    const { id } = raw;
    if (typeof id === 'string' && id) byId.set(id, byId.has(id) ? null : raw);
  }
  return [...byId.entries()].flatMap(([id, raw]) => raw ? [{ id, raw }] : []);
}

function text(value: unknown): string {
  return typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
    ? String(value)
    : '';
}

function coordinate(value: unknown): number {
  const number = Number(text(value));
  return Number.isFinite(number) ? number : 0;
}

export function toFlow(data: DiagramData, diagramType: DiagramType): FlowData {
  const nodes = uniquelyIdentified(data.nodes).map(({ id, raw }) => {
    const position = fields(raw.position);
    const content = fields(raw.data);
    return {
      id,
      type: nodeTypeFor(diagramType),
      position: { x: coordinate(position.x), y: coordinate(position.y) },
      data: { label: text(content.label), content: text(content.content) },
    };
  });

  const edges = uniquelyIdentified(data.edges).flatMap(({ id, raw }) => {
    if (typeof raw.source !== 'string' || typeof raw.target !== 'string') return [];
    return [{
      id,
      source: raw.source,
      target: raw.target,
      sourceHandle: typeof raw.sourceHandle === 'string' ? raw.sourceHandle : null,
      targetHandle: typeof raw.targetHandle === 'string' ? raw.targetHandle : null,
      label: text(raw.label),
    }];
  });

  return { nodes, edges };
}

function mergeItems<T extends { id: string }>(
  originals: unknown[],
  initial: T[],
  current: T[],
  applyEdits: (raw: Record<string, unknown>, before: T, after: T) => unknown,
  serializeNew: (item: T) => unknown,
): unknown[] {
  const initialById = new Map(initial.map((item) => [item.id, item]));
  const remaining = new Map(current.map((item) => [item.id, item]));
  const merged: unknown[] = [];
  for (const original of originals) {
    const raw = fields(original);
    const id = typeof raw.id === 'string' ? raw.id : '';
    const before = initialById.get(id);
    if (!before) {
      merged.push(original);
      continue;
    }
    const after = remaining.get(id);
    if (after) merged.push(applyEdits(raw, before, after));
    remaining.delete(id);
  }
  for (const item of remaining.values()) merged.push(serializeNew(item));
  return merged;
}

// Keep the original document as the source of truth for fields the editor doesn't change.
export function fromFlow(original: DiagramData, initial: FlowData, current: FlowData): DiagramData {
  return {
    ...original,
    nodes: mergeItems(original.nodes, initial.nodes, current.nodes, (raw, before, after) => {
      const { x, y } = after.position;
      const { label, content } = after.data;
      const xChanged = x !== before.position.x;
      const yChanged = y !== before.position.y;
      const labelChanged = label !== before.data.label;
      const contentChanged = content !== before.data.content;
      return {
        ...raw,
        ...((xChanged || yChanged) && {
          position: {
            ...fields(raw.position),
            ...(xChanged && { x }),
            ...(yChanged && { y }),
          },
        }),
        ...((labelChanged || contentChanged) && {
          data: {
            ...fields(raw.data),
            ...(labelChanged && { label }),
            ...(contentChanged && { content }),
          },
        }),
      };
    }, (node) => ({
      id: node.id,
      type: node.type,
      position: node.position,
      data: node.data,
    })),
    edges: mergeItems(original.edges, initial.edges, current.edges, (raw, before, after) => ({
      ...raw,
      ...(after.label !== before.label && { label: text(after.label) }),
    }), (edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      sourceHandle: edge.sourceHandle ?? null,
      targetHandle: edge.targetHandle ?? null,
      label: text(edge.label),
    })),
  };
}

export function byteSize(data: DiagramData): number {
  return new TextEncoder().encode(JSON.stringify(data)).length;
}
