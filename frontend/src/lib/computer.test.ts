import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { computerReady, doOnComputer, findComputer, HELPER_ADDRESS, lookAgain, useComputerStore } from './computer';

const json = (body: unknown) => new Response(JSON.stringify(body));

describe('computer control', () => {
  const fetchMock = vi.fn();
  const permission = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    permission.mockReset().mockResolvedValue({ state: 'prompt' });
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('navigator', { userAgent: 'Windows NT 10.0', permissions: { query: permission } });
    useComputerStore.setState({ state: 'missing' });
  });
  afterEach(() => vi.unstubAllGlobals());

  it('is ready when the helper answers', async () => {
    fetchMock.mockResolvedValue(json({ ready: true }));
    await findComputer();
    expect(computerReady()).toBe(true);
    fetchMock.mockResolvedValue(json({ ready: false }));
    await findComputer();
    expect(useComputerStore.getState().state).toBe('off');
  });

  it('tells a blocked helper from a missing one', async () => {
    fetchMock.mockRejectedValue(new TypeError());
    await findComputer();
    expect(useComputerStore.getState().state).toBe('missing');
    permission.mockResolvedValue({ state: 'denied' });
    await findComputer();
    expect(useComputerStore.getState().state).toBe('blocked');
  });

  it('waits for an answer to the question of the browser', async () => {
    vi.useFakeTimers();
    let fail = (_: unknown) => {};
    fetchMock.mockImplementation(() => new Promise((_, reject) => { fail = reject; }));
    const look = findComputer();
    await vi.advanceTimersByTimeAsync(2500); // Windows needs this long for "nobody there".
    expect(useComputerStore.getState().state).toBe('missing');
    await vi.advanceTimersByTimeAsync(2000);
    expect(useComputerStore.getState().state).toBe('waiting');
    fail(new TypeError());
    await look;
    expect(useComputerStore.getState().state).toBe('waiting');
    lookAgain(); // Does not nag.
    expect(fetchMock).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
    fetchMock.mockResolvedValue(json({ ready: true }));
    await findComputer();
    expect(computerReady()).toBe(true);
  });

  it('does not look on a phone', async () => {
    vi.stubGlobal('navigator', { userAgent: 'iPhone' });
    await findComputer();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('does things one after the other and reports each', async () => {
    const seen: string[] = [];
    fetchMock.mockImplementation(async (url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      seen.push(url === HELPER_ADDRESS ? `do ${body.action}` : `result ${body.id} ${body.ok}`);
      if (body.action === 'open_app') await new Promise((done) => setTimeout(done, 20));
      if (body.action === 'media') throw new TypeError();
      return json({ ok: true, text: 'Fine.' });
    });
    void doOnComputer('{"id":"1","action":"open_app","value":"Notepad"}');
    await doOnComputer('{"id":"2","action":"type_text","value":"Hi"}');
    expect(seen).toEqual(['do open_app', 'result 1 true', 'do type_text', 'result 2 true']);
  });
});
