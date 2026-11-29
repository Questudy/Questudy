/// <reference types="vite/client" />
import { monsterDefinition, type MonsterKind } from './data/monsters.ts';
import monsterAtlasUrl from './assets/exploration/monster-reference.svg?url';
// Assets supplied by the project owner are optional during local UI development.
const assets = import.meta.glob<string>(['./assets/exploration/*.{png,webp,jpg,woff2}', '!./assets/exploration/monster-atlas.png'], {
  eager: true,
  import: 'default',
  query: '?url',
});

export function art(name: string) {
  return assets['./assets/exploration/' + name];
}

export function mapImage(name: string, x: number, y: number, width: number, height: number) {
  const url = art(name);
  return url ? `<image href="${url}" x="${x}" y="${y}" width="${width}" height="${height}" preserveAspectRatio="none"/>` : '';
}

export function monsterSprite(row: number, column: number, className: string, placement?: { x: number; y: number; scale: number }) {
  const viewport = placement
    ? ` x="${placement.x}" y="${placement.y}" width="${170 * placement.scale}" height="${165 * placement.scale}"`
    : '';
  return `<svg class="${className}"${viewport} viewBox="0 0 170 165" aria-hidden="true">
    <svg width="170" height="165" viewBox="${column * 170} ${row * 165} 170 165" overflow="hidden">
      <image href="${monsterAtlasUrl}" width="1020" height="1320"/>
    </svg>
  </svg>`;
}

export function monster(kind: MonsterKind) {
  return monsterSprite(monsterDefinition(kind).row, 0, 'monster-art monster-sprite');
}
