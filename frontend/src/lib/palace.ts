import { apiFetch } from './api';

export type Kind = 'memory' | 'task' | 'plan';

export const KINDS: { kind: Kind; one: string; many: string }[] = [
  { kind: 'memory', one: 'Memory', many: 'Memories' },
  { kind: 'task', one: 'Task', many: 'Tasks' },
  { kind: 'plan', one: 'Plan', many: 'Plans' },
];

export interface Memory {
  id: string;
  text: string;
  label: string;
  topic: string;
  /** What the user said; empty when it is not known. */
  quote: string;
  /** Seconds since 1970. */
  created_at: number;
  kind: Kind;
  /** The year a task or plan is for; 0 when none was named. */
  year: number;
  done: boolean;
}

export interface Palace {
  name: string;
  /** Messages he has not read yet. */
  pending: number;
  /** Reading them failed; he tries again later. */
  problem: boolean;
  memories: Memory[];
}

export interface Dot {
  x: number;
  y: number;
}

export interface TopicDot extends Dot {
  id: string;
  name: string;
  kind: Kind;
  memories: (Memory & Dot)[];
}

/** `now` lets him read what was just said without waiting for a pause. */
export async function fetchPalace(now = false): Promise<Palace> {
  const res = await apiFetch(`/v1/memory/palace${now ? '?now=true' : ''}`);
  if (res.status === 503) throw new Error('His memory is turned off on the server.');
  if (!res.ok) throw new Error('His memory could not be read.');
  return res.json();
}

export async function forgetMemory(id: string): Promise<void> {
  const res = await apiFetch(`/v1/memory/palace/${id}`, { method: 'DELETE' });
  // Already gone is fine too.
  if (!res.ok && res.status !== 404) throw new Error('He could not forget it.');
}

export async function changeMemory(id: string, values: Partial<Pick<Memory, 'kind' | 'year' | 'done'>>): Promise<void> {
  const res = await apiFetch(`/v1/memory/palace/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(values),
  });
  if (!res.ok) throw new Error('That could not be changed.');
}

/** Returns how many were new. */
async function addMemories(memories: unknown[], problem: string): Promise<number> {
  const res = await apiFetch('/v1/memory/palace', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ memories }),
  });
  if (!res.ok) throw new Error(problem);
  return (await res.json()).added;
}

export const addToList = (text: string, kind: Kind, year: number): Promise<number> =>
  addMemories([{ text, label: text.slice(0, 32), kind, year }], 'It could not be added.');

export async function restoreCopy(text: string): Promise<number> {
  let memories: unknown;
  try {
    memories = JSON.parse(text).memories;
  } catch {
    // Said below.
  }
  if (!Array.isArray(memories)) throw new Error('This file is not a copy of his memory.');
  return addMemories(memories, 'The copy could not be put back.');
}

/** The group a dot hangs on: a topic, or the list for its year. */
export function hubOf({ kind, topic, year }: Pick<Memory, 'kind' | 'topic' | 'year'>): string {
  if (kind === 'memory') return topic;
  const list = kind === 'task' ? 'Tasks' : 'Plans';
  return year ? `${list} ${year}` : list;
}

/** In December people plan the next year. */
export const planYear = (now: Date): number => now.getFullYear() + (now.getMonth() === 11 ? 1 : 0);

const TOPIC_RADIUS = 170;
const TOPIC_GAP = 120;
const RING_GAP = 72;
/** Room for a label next to its neighbour. */
const DOT_GAP = 104;

/**
 * Where every dot goes: the user in the middle, topics around, and each topic's
 * memories fanned out behind it. The same memories always give the same map, and
 * topics only move when there is a new one, so the user finds things again.
 */
export function layout(memories: Memory[]): { topics: TopicDot[]; radius: number } {
  const groups = new Map<string, Memory[]>();
  // Memories first, so that tasks and plans sit together.
  for (const { kind } of KINDS) {
    for (const memory of memories.filter((m) => m.kind === kind)) {
      const id = `${kind}:${hubOf(memory)}`;
      const group = groups.get(id);
      if (group) group.push(memory);
      else groups.set(id, [memory]);
    }
  }
  const slice = (2 * Math.PI) / Math.max(groups.size, 3);
  const inner = Math.max(TOPIC_RADIUS, (groups.size * TOPIC_GAP) / (2 * Math.PI));
  let radius = inner;
  const topics = [...groups].map(([id, group], i) => {
    const angle = -Math.PI / 2 + i * slice;
    const placed: (Memory & Dot)[] = [];
    for (let ring = 1; placed.length < group.length; ring += 1) {
      const r = inner + 20 + ring * RING_GAP;
      const fits = Math.max(1, Math.floor((slice * r) / DOT_GAP));
      const row = group.slice(placed.length, placed.length + fits);
      const step = DOT_GAP / r;
      row.forEach((memory, j) => {
        const a = angle + (j - (row.length - 1) / 2) * step;
        placed.push({ ...memory, x: r * Math.cos(a), y: r * Math.sin(a) });
      });
      radius = Math.max(radius, r);
    }
    return { id, name: hubOf(group[0]), kind: group[0].kind, x: inner * Math.cos(angle), y: inner * Math.sin(angle), memories: placed };
  });
  return { topics, radius };
}
