import { afterEach, describe, expect, it, vi } from 'vitest';
import { addReminder, cancelRemindersFor, soonest, whenLabel } from './reminders';

afterEach(() => vi.unstubAllGlobals());

const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe('reminders', () => {
  it('says which day it is', () => {
    const now = new Date(2027, 0, 1, 23, 30);
    const at = (day: number) => new Date(2027, 0, day, 8).getTime() / 1000;
    expect(whenLabel(at(1), now)).toMatch(/^Today, /);
    expect(whenLabel(at(2), now)).toMatch(/^Tomorrow, /);
    expect(whenLabel(at(4), now)).toContain('4');
  });

  it('gives local time to the date field', () => {
    expect(soonest(new Date(2027, 0, 1, 6, 5))).toBe('2027-01-01T06:05');
  });

  it('cancels only the reminder of the finished task', async () => {
    const rows = [{ id: 'a', text: 'Call mum', at: 1, sent: true }, { id: 'b', text: 'Run', at: 1, sent: true }];
    const fetched = vi.fn(async (_url: string, init?: RequestInit) =>
      reply(init?.method === 'DELETE' ? { gone: true } : { on: true, code: '', reminders: rows }));
    vi.stubGlobal('fetch', fetched);
    await cancelRemindersFor('call mum');
    const deleted = fetched.mock.calls.filter(([, init]) => init?.method === 'DELETE').map(([url]) => url);
    expect(deleted).toHaveLength(1);
    expect(deleted[0]).toMatch(/\/v1\/reminders\/a$/);
  });

  it('says that the task was saved when the reminder was not', async () => {
    vi.stubGlobal('fetch', async () => reply({ detail: 'The phone is not connected yet.' }, 409));
    await expect(addReminder('Run', new Date())).rejects.toThrow('The task is saved, but without a reminder. The phone is not connected yet.');
  });
});
