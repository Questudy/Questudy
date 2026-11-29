export const monsterCatalog = [
  { kind: 'book', name: '북미믹', row: 0 },
  { kind: 'pencil', name: '연필벌레', row: 1 },
  { kind: 'bat', name: '오리가미 박쥐', row: 2 },
  { kind: 'eraser-golem', name: '지우개 골렘', row: 3 },
  { kind: 'eraser-crab', name: '지우개 게', row: 4 },
  { kind: 'scorpion', name: '연필 전갈', row: 5 },
  { kind: 'mantis', name: '삼각자 사마귀', row: 6 },
  { kind: 'captain', name: '붉은 대장', row: 7 },
] as const;

export type MonsterKind = typeof monsterCatalog[number]['kind'];

export function monsterDefinition(kind: MonsterKind) {
  return monsterCatalog.find(monster => monster.kind === kind)!;
}

export function monstersForNode(nodeId: string) {
  const seed = [...nodeId].reduce((sum, character, index) => sum + character.charCodeAt(0) * (index + 3), 0);
  const count = 1 + seed % 3;
  const encounter: Array<typeof monsterCatalog[number]> = [];
  let cursor = seed % monsterCatalog.length;
  while (encounter.length < count) {
    const candidate = monsterCatalog[cursor % monsterCatalog.length];
    if (!encounter.some(monster => monster.kind === candidate.kind)) encounter.push(candidate);
    // Three is coprime with the eight-monster roster, so every kind is
    // visited before the sequence repeats.
    cursor += 3;
  }
  return encounter;
}
