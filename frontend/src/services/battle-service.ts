import { monstersForNode, type MonsterKind } from '../data/monsters.ts';

export type MonsterVisualState = 'idle' | 'selected' | 'hit' | 'attack' | 'defeated';
export type BattleStatus = 'active' | 'victory' | 'defeat';

export interface BattleMonster {
  id: string;
  name: string;
  kind: MonsterKind;
  maxHp: number;
  currentHp: number;
  visualState: MonsterVisualState;
  questionId: string;
}

export interface BattleQuestion {
  id: string;
  content: string;
  choices: string[];
  explanation: string;
  source: string;
}

export interface BattleSnapshot {
  id: string;
  nodeId: string;
  nodeTitle: string;
  status: BattleStatus;
  playerHp: number;
  playerMaxHp: number;
  selectedMonsterId: string | null;
  monsters: BattleMonster[];
  questions: BattleQuestion[];
  lastResult: null | {
    monsterId: string;
    correct: boolean;
    selectedAnswer: number;
    correctAnswer: number;
    explanation: string;
    source: string;
    damageTaken: number;
  };
}

export interface BattleService {
  startBattle(nodeId: string, nodeTitle: string, playerHp: number): Promise<BattleSnapshot>;
  getBattleState(battleId: string): Promise<BattleSnapshot>;
  selectMonster(battleId: string, monsterId: string): Promise<BattleSnapshot>;
  submitAnswer(battleId: string, monsterId: string, answer: number): Promise<BattleSnapshot>;
  useRecoveryPotion(battleId: string): Promise<BattleSnapshot>;
  setMonsterVisualState(battleId: string, monsterId: string, state: MonsterVisualState): Promise<BattleSnapshot>;
}

type StoredBattle = BattleSnapshot & { answers: Record<string, number> };

const questionBank = [
  {
    content: '관계형 데이터베이스에서 각 행을 유일하게 식별하는 속성은 무엇일까요?',
    choices: ['외래 키', '기본 키', '중복 키', '정렬 키'],
    answer: 1,
    explanation: '기본 키는 테이블의 각 튜플을 유일하게 식별하며 NULL과 중복을 허용하지 않아요.',
    source: '학습 주제 · 기본 키와 무결성',
  },
  {
    content: '부분 함수 종속을 제거해 도달하는 정규형은 무엇일까요?',
    choices: ['제1정규형', '제2정규형', '제3정규형', 'BCNF'],
    answer: 1,
    explanation: '제2정규형은 제1정규형을 만족하면서 기본 키의 일부에만 종속되는 속성을 제거한 상태예요.',
    source: '학습 주제 · 제2정규형',
  },
  {
    content: 'SQL에서 조건에 맞는 행만 고를 때 사용하는 절은 무엇일까요?',
    choices: ['ORDER BY', 'GROUP BY', 'WHERE', 'HAVING ONLY'],
    answer: 2,
    explanation: 'WHERE 절은 FROM으로 가져온 행 중 조건식이 참인 행만 선택해요.',
    source: '학습 주제 · SELECT와 조건식',
  },
  {
    content: '트랜잭션의 변경 결과가 영구적으로 보존되는 성질은 무엇일까요?',
    choices: ['원자성', '일관성', '격리성', '지속성'],
    answer: 3,
    explanation: '지속성은 성공적으로 완료된 트랜잭션의 결과가 장애 이후에도 보존되는 성질이에요.',
    source: '학습 주제 · ACID',
  },
] as const;

type PracticeQuestion = Omit<BattleQuestion, 'id' | 'choices'> & { choices: readonly string[]; answer: number };

function practice(source: string, content: string, choices: string[], answer: number, explanation: string): PracticeQuestion {
  return { source: '학습 주제 · ' + source, content, choices, answer, explanation };
}

const modeling = [
  practice('ER 모델', 'ER 모델에서 학생과 수업 사이의 수강은 무엇으로 표현할까요?', ['속성', '관계', '도메인', '인덱스'], 1, '수강은 두 개체 유형 사이의 연관성을 나타내는 관계예요.'),
  practice('개체와 속성', '학생 테이블에서 이름은 어떤 요소인가요?', ['관계', '튜플', '속성', '트랜잭션'], 2, '이름은 학생의 특성을 나타내는 속성이에요.'),
  questionBank[0],
];
const normalization = [
  questionBank[1],
  practice('함수 종속', 'X → Y가 성립할 때 같은 X 값을 가진 두 행의 Y 값은 어떨까요?', ['항상 같아요', '항상 달라요', '항상 NULL이에요', '비교할 수 없어요'], 0, 'X 값이 Y 값을 결정하므로 X가 같으면 Y도 같아야 해요.'),
  practice('정규화', '정규화로 줄이려는 문제는 무엇일까요?', ['데이터 암호화', '네트워크 지연', '중복에 따른 갱신 이상', '접속 권한'], 2, '데이터 중복을 줄이면 삽입·삭제·갱신 중 발생하는 이상을 줄일 수 있어요.'),
];
const sql = [
  questionBank[2],
  practice('관계 대수', '두 릴레이션의 모든 튜플 조합을 만드는 연산은 무엇일까요?', ['셀렉트 (σ)', '프로젝트 (π)', '카티션 프로덕트 (×)', '자연 조인 (⋈)'], 2, '카티션 프로덕트는 한 릴레이션의 각 튜플을 다른 릴레이션의 모든 튜플과 짝지어요.'),
  practice('SQL 집계', '같은 값을 가진 행을 묶어 집계할 때 사용하는 절은 무엇일까요?', ['ORDER BY', 'GROUP BY', 'DISTINCT', 'VALUES'], 1, 'GROUP BY는 지정한 열 값이 같은 행을 그룹으로 묶어요.'),
];
const transactions = [
  questionBank[3],
  practice('트랜잭션', '커밋하지 않은 변경을 취소할 때 사용하는 명령은 무엇일까요?', ['COMMIT', 'SELECT', 'ROLLBACK', 'GRANT'], 2, 'ROLLBACK은 아직 확정하지 않은 트랜잭션 변경을 취소해요.'),
  practice('격리성', '다른 트랜잭션이 아직 커밋하지 않은 값을 읽는 현상은 무엇일까요?', ['더티 리드', '정규화', '조인', '체크포인트'], 0, '더티 리드는 아직 확정되지 않아 롤백될 수 있는 값을 읽는 현상이에요.'),
];

function questionsForNode(nodeId: string): readonly PracticeQuestion[] {
  const number = Number(nodeId.slice(1));
  if (number >= 16 && number <= 19) return transactions;
  if ([8, 9, 21, 22, 23, 25].includes(number)) return number === 9 ? [sql[1], sql[0], sql[2]] : sql;
  if ([4, 5, 6, 7, 24].includes(number)) return normalization;
  return modeling;
}

const clone = <T>(value: T): T => structuredClone(value);

export function createMockBattleService({ delay = 120 } = {}): BattleService {
  const battles = new Map<string, StoredBattle>();
  let sequence = 0;
  const wait = async () => { if (delay) await new Promise(resolve => setTimeout(resolve, delay)); };
  const find = (id: string) => {
    const battle = battles.get(id);
    if (!battle) throw new Error('전투를 찾을 수 없어요.');
    return battle;
  };
  const publicSnapshot = (battle: StoredBattle): BattleSnapshot => {
    const { answers: _answers, ...snapshot } = battle;
    return clone(snapshot);
  };

  return {
    async startBattle(nodeId, nodeTitle, playerHp) {
      await wait();
      if (nodeId === 'n1') throw new Error('출발 지점에서는 전투를 시작할 수 없어요.');
      const encounter = monstersForNode(nodeId);
      const pool = questionsForNode(nodeId);
      const picked = Array.from({ length: encounter.length }, (_, index) => pool[index]);
      const id = `battle-${++sequence}`;
      const questions = picked.map((question, index) => ({
        id: `${id}-q${index + 1}`,
        content: question.content,
        choices: [...question.choices],
        explanation: question.explanation,
        source: question.source,
      }));
      const monsters: BattleMonster[] = encounter.map((definition, index) => ({
        id: `${id}-m${index + 1}`, name: definition.name, kind: definition.kind,
        maxHp: 1, currentHp: 1, visualState: index === 0 ? 'selected' : 'idle', questionId: questions[index].id,
      }));
      const battle: StoredBattle = {
        id, nodeId, nodeTitle, status: 'active', playerHp, playerMaxHp: 10,
        selectedMonsterId: monsters[0].id, monsters, questions, lastResult: null,
        answers: Object.fromEntries(questions.map((question, index) => [question.id, picked[index].answer])),
      };
      battles.set(id, battle);
      return publicSnapshot(battle);
    },
    async getBattleState(battleId) {
      await wait();
      return publicSnapshot(find(battleId));
    },
    async selectMonster(battleId, monsterId) {
      await wait();
      const battle = find(battleId);
      if (battle.status !== 'active') throw new Error('이미 끝난 전투예요.');
      const monster = battle.monsters.find(candidate => candidate.id === monsterId && candidate.currentHp > 0);
      if (!monster) throw new Error('선택할 수 없는 몬스터예요.');
      battle.selectedMonsterId = monsterId;
      battle.lastResult = null;
      battle.monsters.forEach(candidate => {
        if (candidate.currentHp > 0) candidate.visualState = candidate.id === monsterId ? 'selected' : 'idle';
      });
      return publicSnapshot(battle);
    },
    async submitAnswer(battleId, monsterId, answer) {
      await wait();
      const battle = find(battleId);
      if (battle.status !== 'active') throw new Error('이미 끝난 전투예요.');
      const monster = battle.monsters.find(candidate => candidate.id === monsterId && candidate.currentHp > 0);
      if (!monster || battle.selectedMonsterId !== monsterId) throw new Error('먼저 공격할 몬스터를 선택해 주세요.');
      const question = battle.questions.find(candidate => candidate.id === monster.questionId)!;
      if (!Number.isInteger(answer) || answer < 0 || answer >= question.choices.length) throw new Error('답안을 선택해 주세요.');
      const correctAnswer = battle.answers[question.id];
      const correct = answer === correctAnswer;
      if (correct) {
        monster.currentHp = 0;
        monster.visualState = 'hit';
      }
      const survivors = battle.monsters.filter(candidate => candidate.currentHp > 0);
      const damageTaken = correct ? 0 : Math.min(battle.playerHp, survivors.length);
      battle.playerHp = Math.max(0, battle.playerHp - damageTaken);
      battle.lastResult = { monsterId, correct, selectedAnswer: answer, correctAnswer, explanation: question.explanation, source: question.source, damageTaken };
      if (battle.playerHp === 0) {
        battle.status = 'defeat';
        battle.selectedMonsterId = null;
        survivors.forEach(candidate => { candidate.visualState = 'attack'; });
      } else if (!survivors.length) {
        battle.status = 'victory';
        battle.selectedMonsterId = null;
      } else {
        const next = survivors[0];
        battle.selectedMonsterId = correct ? next.id : monster.id;
        survivors.forEach(candidate => {
          candidate.visualState = correct ? (candidate.id === battle.selectedMonsterId ? 'selected' : 'idle') : 'attack';
        });
      }
      return publicSnapshot(battle);
    },
    async useRecoveryPotion(battleId) {
      const battle = find(battleId);
      if (battle.status !== 'active') throw new Error('이미 끝난 전투예요.');
      battle.playerHp = Math.min(battle.playerMaxHp, battle.playerHp + 3);
      return publicSnapshot(battle);
    },
    async setMonsterVisualState(battleId, monsterId, state) {
      const battle = find(battleId);
      const monster = battle.monsters.find(candidate => candidate.id === monsterId);
      if (!monster) throw new Error('몬스터를 찾을 수 없어요.');
      monster.visualState = state;
      return publicSnapshot(battle);
    },
  };
}

export const battleService = createMockBattleService();

