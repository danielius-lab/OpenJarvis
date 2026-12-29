import { apiFetch } from './api';

export interface Memory {
  id: string;
  text: string;
  label: string;
  topic: string;
  /** What the user said; empty when it is not known. */
  quote: string;
  /** Seconds since 1970. */
  created_at: number;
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
  name: string;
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

export async function restoreCopy(text: string): Promise<number> {
  let memories: unknown;
  try {
    memories = JSON.parse(text).memories;
  } catch {
    // Said below.
  }
  if (!Array.isArray(memories)) throw new Error('This file is not a copy of his memory.');
  const res = await apiFetch('/v1/memory/palace', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ memories }),
  });
  if (!res.ok) throw new Error('The copy could not be put back.');
  return (await res.json()).added;
}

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
  for (const memory of memories) {
    const group = groups.get(memory.topic);
    if (group) group.push(memory);
    else groups.set(memory.topic, [memory]);
  }
  const slice = (2 * Math.PI) / Math.max(groups.size, 3);
  const inner = Math.max(TOPIC_RADIUS, (groups.size * TOPIC_GAP) / (2 * Math.PI));
  let radius = inner;
  const topics = [...groups].map(([name, group], i) => {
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
    return { name, x: inner * Math.cos(angle), y: inner * Math.sin(angle), memories: placed };
  });
  return { topics, radius };
}
