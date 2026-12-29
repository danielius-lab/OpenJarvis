import { describe, expect, it } from 'vitest';
import { layout, restoreCopy, type Memory } from './palace';

const make = (count: number, topics: number): Memory[] =>
  Array.from({ length: count }, (_, i) => ({
    id: `${i}`, text: `Fact ${i}`, label: `Fact ${i}`, topic: `Topic ${i % topics}`, quote: '', created_at: 0,
  }));

describe('memory map', () => {
  it.each([[1, 1], [6, 2], [60, 7], [300, 16]])('places %i memories in %i topics without overlap', (count, topics) => {
    const map = layout(make(count, topics));
    const dots = [{ x: 0, y: 0 }, ...map.topics, ...map.topics.flatMap((t) => t.memories)];
    expect(dots).toHaveLength(1 + topics + count);
    dots.forEach((a, i) => dots.slice(i + 1).forEach((b) => {
      expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(40);
    }));
    dots.forEach((d) => expect(Math.hypot(d.x, d.y)).toBeLessThanOrEqual(map.radius + 0.001));
  });

  it('keeps every topic in place when a memory is added', () => {
    const before = layout(make(6, 3)).topics.map((t) => [t.x, t.y]);
    expect(layout(make(7, 3)).topics.map((t) => [t.x, t.y])).toEqual(before);
  });

  it('refuses a file that is not a copy', async () => {
    await expect(restoreCopy('hello')).rejects.toThrow('not a copy');
    await expect(restoreCopy('{"a":1}')).rejects.toThrow('not a copy');
  });
});
