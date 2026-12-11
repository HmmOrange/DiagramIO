import { describe, expect, it } from 'vitest';
import type { DiagramData } from '../../src/api/types';
import { fromFlow, toFlow } from '../../src/editor/convert';

const data: DiagramData = {
  schema: { revision: 2 },
  nodes: [
    {
      id: 'customer',
      type: 'custom-table',
      position: { x: 20.25, y: 18.75, units: 'px' },
      data: { label: 'Customer', keys: ['id'] },
    },
    { id: 'order', position: { x: 50.5, y: 75 }, data: { label: 'Order' } },
    null,
    { id: 'duplicate', opaque: 1 },
    { id: 'duplicate', opaque: 2 },
  ],
  edges: [
    { id: 'relation', source: 'customer', target: 'order', data: { cardinality: '1:N' } },
    { id: 'opaque-edge', owner: 'another client' },
  ],
};

describe('diagram JSON in the editor', () => {
  it('round-trips an empty diagram and a diagram from another client', () => {
    for (const original of [{ nodes: [], edges: [] }, data]) {
      const initial = toFlow(original, 'ERD');
      expect(fromFlow(original, initial, initial)).toStrictEqual(original);
    }
  });

  it('saves only changed fields and deletes only the removed edge', () => {
    const initial = toFlow(data, 'ERD');
    const [customer, order] = initial.nodes;
    const updated = fromFlow(data, initial, {
      nodes: [{ ...customer, position: { x: 21.125, y: 18.75 }, data: { ...customer.data, label: 'Buyer' } }, order],
      edges: [],
    });

    expect(updated).toStrictEqual({
      ...data,
      nodes: [{
        id: 'customer',
        type: 'custom-table',
        position: { x: 21.125, y: 18.75, units: 'px' },
        data: { label: 'Buyer', keys: ['id'] },
      }, ...data.nodes.slice(1)],
      edges: [data.edges[1]],
    });
  });
});
