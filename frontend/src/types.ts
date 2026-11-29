// 백엔드 응답 형태. 필드는 engine/game/view.py(build_snapshot·build_result)와 backend/game_api.py를 따른다.
// 화면은 이 값을 표시만 하고, 정답·피해·입장 가능 여부·진행도는 직접 판정하지 않는다.

export type Difficulty = 'easy' | 'normal' | 'hard';
export type NodeStatus = 'current' | 'completed' | 'available' | 'locked' | 'failed';
export type Phase = 'explore' | 'battle' | 'reward' | 'review' | 'ended';
export type Outcome = 'first_try_correct' | 'retry_correct' | 'passed' | 'excluded' | 'unresolved';

export interface MaterialFile { file_name: string; first_page: number; page_count: number }

export interface MapSummary {
  files?: MaterialFile[];
  mapId: string;
  title: string;
  fileName: string;
  pageCount: number;
  difficulty: Difficulty;
  favorite: boolean;
  status: 'active' | 'completed' | 'ended';
  progress: { completed: number; total: number; percent: number };
  player: { hp: number; maxHp: number };
  createdAt: number;
  updatedAt: number;
  playSeconds?: number;
}

export interface Reveal {
  answerIndex: number;
  explanation: string;
  sourcePage: number;
  sourceExcerpt: string;
}

export interface MapNode {
  id: string;
  kind: 'start' | 'battle';
  title: string;
  x: number;
  y: number;
  areaId: string | null;
  description: string;
  concepts: string[];
  monsterCount: number;
  enemyKinds?: string[];
  failures: number;
  pages: [number, number] | null;
  status: NodeStatus;
  cleared: boolean;
  reviewable?: boolean;
  wrongNoteCount?: number;
}

export interface MapArea {
  id: string;
  name: string;
  fileName: string;
  documentTitle: string;
  pages: number;
  color: string;
  dark: string;
  light: string;
  label: [number, number];
  bounds: [number, number, number, number];
  nodeIds: string[];
}

export interface EnemyView {
  slot: number;
  kind: string;
  status: 'current' | 'waiting' | 'defeated' | 'passed' | 'excluded';
  question?: { id: string; question: string; options: string[] };
  reveal?: Reveal;
  outcome?: Outcome | null;
}

export interface BattleView {
  nodeId: string;
  attempt: number;
  remaining: number;
  total: number;
  currentSlot: number | null;
  current: null | {
    slot: number;
    kind: string;
    damageIfWrong: number;
    question: { id: string; question: string; options: string[]; triedChoices: number[] };
  };
  enemies: EnemyView[];
}

export interface ReviewView {
  nodeId: string;
  index: number;
  total: number;
  current: { id: string; question: string; options: string[]; triedChoices: number[] };
  solved: { id: string; question: string; options: string[]; reveal: Reveal }[];
}

export interface WrongNote {
  total: number;
  nodes: {
    nodeId: string;
    title: string;
    entries: {
      questionId: string; question: string; options: string[]; outcome: Outcome;
      wrongChoices: number[]; reviewWrongChoices: number[]; reviewCount: number; reveal: Reveal;
    }[];
  }[];
}

export interface RewardView {
  nodeId: string;
  options: { index: number; item: 'recovery' | 'pass'; quantity: number }[];
}

export interface Snapshot {
  id: string;
  title: string;
  difficulty: { level: number; max: number };
  world: { width: number; height: number };
  areas: MapArea[];
  nodes: MapNode[];
  edges: { from: string; to: string }[];
  player: { hp: number; maxHp: number };
  inventory: { recovery: number; pass: number };
  session: {
    currentNodeId: string;
    completed: string[];
    reachable: string[];
    status: 'active' | 'ended';
    phase: Phase;
    endReason: 'completed' | 'user_ended' | null;
  };
  progress: { completed: number; total: number; percent: number };
  battle: BattleView | null;
  reward: RewardView | null;
  review: ReviewView | null;
  rules: { recoveryAmount: number; wrongAnswerDamage: number; hpAfterFailure: number };
  meta: MapSummary;
}

export interface GameEvent {
  type: string;
  [key: string]: unknown;
}

export interface ActionResponse {
  snapshot: Snapshot;
  events: GameEvent[];
}

export interface ResultQuestion {
  id: string;
  question: string;
  options: string[];
  outcome: Outcome;
  wrongChoices: number[];
  reveal?: Reveal;
}

export interface Result {
  mapId: string;
  title: string;
  status: 'active' | 'completed' | 'ended';
  endReason: 'completed' | 'user_ended' | null;
  progress: { completed: number; total: number; percent: number };
  turns: number;
  nodeFailures: number;
  outcomes: Record<Outcome, number>;
  nodes: { id: string; title: string; status: string; questions: ResultQuestion[] }[];
  meta: MapSummary;
}

export interface Material {
  material_id: string;
  page_count: number;
  pages: { page_number: number; text_status: 'extracted' | 'no_text' | 'extraction_failed' }[];
}

export interface Job {
  job_id: string;
  status: 'running' | 'done' | 'failed';
  stage: 'reading' | 'scope' | 'questions' | 'map' | 'done';
  map_id: string | null;
  error: { code: string; message: string; stage?: string; detail?: string } | null;
  question_count: number | null;
  questions_done?: number;
  title?: string;
}
