import test from 'node:test';
import assert from 'node:assert/strict';
import { createMockBattleService } from '../src/services/battle-service.ts';

test('a correct answer defeats the one-HP target without a counterattack', async () => {
  const service = createMockBattleService({ delay: 0 });
  let battle = await service.startBattle('n5', '함수 종속', 8);
  const target = battle.monsters[0];
  assert.equal(target.maxHp, 1);
  battle = await service.submitAnswer(battle.id, target.id, 1);
  assert.equal(battle.monsters[0].currentHp, 0);
  assert.equal(battle.playerHp, 8);
  assert.equal(battle.lastResult?.damageTaken, 0);
  assert.equal(battle.monsters[0].visualState, 'hit');
  assert.ok(battle.monsters.every(monster => monster.visualState !== 'attack'));
  assert.equal(battle.status, 'active');
  assert.equal(battle.selectedMonsterId, battle.monsters[1].id);
});

test('wrong answers preserve the monster and can end in defeat', async () => {
  const service = createMockBattleService({ delay: 0 });
  let battle = await service.startBattle('n5', '함수 종속', 2);
  const target = battle.monsters[0];
  battle = await service.submitAnswer(battle.id, target.id, 0);
  assert.equal(battle.lastResult?.correct, false);
  assert.equal(battle.monsters[0].currentHp, 1);
  assert.equal(battle.playerHp, 0);
  assert.equal(battle.status, 'defeat');
  assert.ok(battle.monsters.every(monster => monster.visualState === 'attack'));
});

test('an incorrect choice can be retried and the final correct answer wins', async () => {
  const service = createMockBattleService({ delay: 0 });
  let battle = await service.startBattle('n3', '키와 무결성', 8);
  assert.equal(battle.monsters.length, 1);
  const target = battle.monsters[0];
  battle = await service.submitAnswer(battle.id, target.id, 0);
  assert.equal(battle.monsters[0].visualState, 'attack');
  assert.equal(battle.selectedMonsterId, target.id);
  assert.equal(battle.playerHp, 7);
  battle = await service.submitAnswer(battle.id, target.id, 1);
  assert.equal(battle.status, 'victory');
  assert.equal(battle.playerHp, 7);
  assert.equal(battle.lastResult?.monsterId, target.id);
});

test('different nodes receive distinct encounters of one to three monsters', async () => {
  const service = createMockBattleService({ delay: 0 });
  const first = await service.startBattle('n5', '함수 종속', 8);
  const second = await service.startBattle('n8', 'SELECT 시작', 8);
  const counts = await Promise.all(['n3', 'n4', 'n5'].map(id => service.startBattle(id, id, 8)));
  assert.ok(first.monsters.length >= 1 && first.monsters.length <= 3);
  assert.ok(second.monsters.length >= 1 && second.monsters.length <= 3);
  assert.equal(new Set(first.monsters.map(monster => monster.kind)).size, first.monsters.length);
  assert.equal(new Set(second.monsters.map(monster => monster.kind)).size, second.monsters.length);
  assert.notDeepEqual(first.monsters.map(monster => monster.kind), second.monsters.map(monster => monster.kind));
  assert.deepEqual(counts.map(battle => battle.monsters.length).sort(), [1, 2, 3]);
  await assert.rejects(service.startBattle('n1', '출발 지점', 8), /전투를 시작할 수/);
});

test('a recovery potion restores up to three HP without exceeding maximum HP', async () => {
  const service = createMockBattleService({ delay: 0 });
  const before = await service.startBattle('n3', '키와 무결성', 6);
  const healed = await service.useRecoveryPotion(before.id);
  assert.equal(healed.playerHp, 9);
  const capped = await service.useRecoveryPotion(before.id);
  assert.equal(capped.playerHp, 10);
  assert.equal(capped.selectedMonsterId, before.selectedMonsterId);
  assert.equal(capped.monsters[0].currentHp, 1);
});
