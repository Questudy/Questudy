export type State = 'clear' | 'ready' | 'locked';
export type Route = 'green' | 'blue' | 'purple';
type LearningNode = {
  id: string;
  state: State;
  title: string;
  file?: string;
  color: Route;
  children: string[];
};
export type StageNode = LearningNode & { x: number; y: number; pageStart: number; pageEnd: number };
export const previewPageCount = 100;

const lessons: LearningNode[] = [
  { id: 'n1', state: 'clear', title: '첫 번째 관문', file: '정규화', color: 'blue', children: ['n2', 'n8', 'n16'] },
  { id: 'n2', state: 'clear', title: '관계형 모델', color: 'blue', children: ['n3'] },
  { id: 'n3', state: 'clear', title: '키와 무결성', color: 'blue', children: ['n4'] },
  { id: 'n4', state: 'clear', title: '정규화', color: 'blue', children: ['n5', 'n10'] },
  { id: 'n5', state: 'ready', title: '함수 종속', color: 'blue', children: ['n6'] },
  { id: 'n6', state: 'locked', title: '고급 정규화', color: 'blue', children: ['n7'] },
  { id: 'n7', state: 'locked', title: '정규화 완료', color: 'blue', children: ['n24'] },
  { id: 'n8', state: 'ready', title: 'SELECT 시작', file: 'SQL 실습', color: 'purple', children: ['n9', 'n21'] },
  { id: 'n9', state: 'locked', title: 'JOIN', color: 'purple', children: ['n25'] },
  { id: 'n10', state: 'clear', title: '데이터 모델', color: 'green', children: ['n11', 'n12'] },
  { id: 'n11', state: 'clear', title: '개체와 속성', color: 'green', children: ['n13'] },
  { id: 'n12', state: 'ready', title: 'ER 모델', color: 'green', children: ['n14'] },
  { id: 'n13', state: 'clear', title: '스키마', color: 'green', children: ['n15'] },
  { id: 'n14', state: 'locked', title: '관계 변환', color: 'green', children: ['n20'] },
  { id: 'n15', state: 'ready', title: '데이터베이스 시작', file: '데이터 모델링', color: 'green', children: [] },
  { id: 'n16', state: 'ready', title: '트랜잭션', file: '트랜잭션과 저장', color: 'green', children: ['n17', 'n19'] },
  { id: 'n17', state: 'locked', title: '동시성 제어', color: 'green', children: ['n18'] },
  { id: 'n18', state: 'locked', title: '복구와 로그', color: 'green', children: [] },
  { id: 'n19', state: 'locked', title: '인덱스 설계', color: 'green', children: [] },
  { id: 'n20', state: 'locked', title: '모델링 실습', color: 'green', children: [] },
  { id: 'n21', state: 'locked', title: '집계와 그룹', color: 'purple', children: ['n22', 'n23'] },
  { id: 'n22', state: 'locked', title: '서브쿼리', color: 'purple', children: [] },
  { id: 'n23', state: 'locked', title: '뷰 만들기', color: 'purple', children: [] },
  { id: 'n24', state: 'locked', title: '스키마 설계 실습', color: 'blue', children: [] },
  { id: 'n25', state: 'locked', title: 'SQL 종합 문제', color: 'purple', children: [] },
];

// The lecture order is independent of the order a learner explores the map.
const lectureOrder = [
  'n15', 'n13', 'n11', 'n10', 'n12', 'n14', 'n20', 'n2', 'n3', 'n1',
  'n4', 'n5', 'n6', 'n7', 'n24', 'n8', 'n9', 'n21', 'n22', 'n23',
  'n25', 'n16', 'n17', 'n18', 'n19',
];
// Compass bearings in screen coordinates. These affect placement only.
const bearings: Record<string, number> = {
  n2: 216, n3: 175, n4: 205, n5: 120, n6: 123, n7: 110,
  n8: 48, n9: 12, n10: 315, n11: 320, n12: 355, n13: 338, n14: 35, n15: 20,
  n16: 337, n17: 344, n18: 5, n19: 290, n20: 351, n21: 100,
  n22: 64, n23: 146, n24: 12, n25: 43,
};

export function createExplorationLayout(): StageNode[] {
  const byId = new Map(lessons.map(node => [node.id, node]));
  const placed = new Map<string, StageNode>();

  function place(id: string, x: number, y: number, bearing: number) {
    const node = byId.get(id);
    if (!node || placed.has(id)) return;
    const index = lectureOrder.indexOf(id);
    const pageStart = Math.floor(index * previewPageCount / lectureOrder.length) + 1;
    const pageEnd = Math.floor((index + 1) * previewPageCount / lectureOrder.length);
    placed.set(id, { ...node, x, y, pageStart, pageEnd });
    node.children.forEach((child, index) => {
      const spread = (index - (node.children.length - 1) / 2) * 51;
      const layerBearing = node.id === 'n1' ? -90 + index * 137.5 : bearing + spread;
      const direction = bearings[child] ?? layerBearing;
      const radians = direction * Math.PI / 180;
      const distance = child === 'n16' ? 160 : 103 + (index % 3) * 11;
      place(child, x + Math.cos(radians) * distance, y + Math.sin(radians) * distance, direction);
    });
  }

  place('n1', 0, 0, 0);
  return [...placed.values()];
}

export function clearBattle(node: StageNode, nodes: ReadonlyMap<string, StageNode>) {
  if (node.state !== 'ready') return false;
  node.state = 'clear';
  for (const id of node.children) {
    const child = nodes.get(id);
    if (child?.state === 'locked') child.state = 'ready';
  }
  return true;
}
