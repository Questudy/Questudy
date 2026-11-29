import test from 'node:test';
import assert from 'node:assert/strict';
import { clearBattle, createExplorationLayout } from '../src/data/exploration.ts';

test('the map places all existing battles around the central start node', () => {
  const nodes = createExplorationLayout();
  assert.equal(nodes.length, 25);
  const pages = nodes.flatMap(node => Array.from({ length: 4 }, (_, i) => node.pageStart + i)).sort((a, b) => a - b);
  assert.deepEqual(pages, Array.from({ length: 100 }, (_, i) => i + 1));
  assert.ok(nodes.every(node => node.pageEnd === node.pageStart + 3));
  assert.deepEqual([nodes[0].x, nodes[0].y], [0, 0]);
  const ids = new Set(nodes.map(node => node.id));
  assert.equal(ids.size, nodes.length);
  for (const node of nodes) assert.ok(node.children.every(id => ids.has(id)));
  assert.ok(nodes.some(node => node.x < 0) && nodes.some(node => node.x > 0));
  assert.ok(nodes.some(node => node.y < 0) && nodes.some(node => node.y > 0));
});

test('only nodes directly adjacent to cleared nodes are initially available', () => {
  const nodes = createExplorationLayout();
  const parents = new Map<string, string[]>();
  for (const node of nodes) for (const child of node.children) parents.set(child, [...(parents.get(child) ?? []), node.id]);
  const byId = new Map(nodes.map(node => [node.id, node]));
  assert.equal(nodes.filter(node => node.state === 'clear').length, 7);
  for (const node of nodes.filter(node => node.state === 'ready')) {
    assert.ok((parents.get(node.id) ?? []).some(id => byId.get(id)?.state === 'clear'), `${node.id} must touch a cleared node`);
  }
});

test('completing a battle reveals its adjacent battle only, once', () => {
  const byId = new Map(createExplorationLayout().map(node => [node.id, node]));
  const current = byId.get('n5')!;
  const next = byId.get('n6')!;
  const later = byId.get('n7')!;
  assert.equal(clearBattle(next, byId), false);
  assert.equal(clearBattle(current, byId), true);
  assert.equal(current.state, 'clear');
  assert.equal(next.state, 'ready');
  assert.equal(later.state, 'locked');
  assert.equal(clearBattle(current, byId), false);
});
