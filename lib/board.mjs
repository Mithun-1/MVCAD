// The agent's message board, below Section view in the viewer: one short text about what the agent is doing now.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { writeJson } from './case.mjs';

export const BOARD_FILE = 'review/board.json';
export const BOARD_LIMIT = 200;

export function readBoard(dir) {
  const path = join(dir, BOARD_FILE);
  return existsSync(path) ? JSON.parse(readFileSync(path, 'utf8').replace(/^\uFEFF/, '')) : { text: '' };
}

// Replaces what is on the board; an empty text clears it.
export async function writeBoard(dir, text) {
  text = String(text ?? '').trim().replace(/\s+/g, ' ');
  if (text.length > BOARD_LIMIT) throw new Error(`The board takes ${BOARD_LIMIT} characters, this has ${text.length}. Say only what you are doing now.`);
  await writeJson(join(dir, BOARD_FILE), { text, updated: new Date().toISOString() });
}
