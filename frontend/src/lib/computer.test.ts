import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { computerReady, doOnComputer, findComputer, HELPER_ADDRESS, NEWEST_HELPER, phaseFor, useComputerStore } from './computer';
import { clapHelper } from './clap-helper';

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

  it('knows whether the helper is new enough to see', async () => {
    fetchMock.mockResolvedValue(json({ ready: true, sees: true, version: 3 }));
    await findComputer();
    expect(useComputerStore.getState().version).toBe(3);
    fetchMock.mockResolvedValue(json({ ready: true, sees: true }));
    await findComputer();
    expect(useComputerStore.getState().version).toBe(2);
    fetchMock.mockResolvedValue(json({ ready: true }));
    await findComputer();
    expect(useComputerStore.getState().version).toBe(1);
  });

  it('passes on what the helper saw', async () => {
    const seen = { ok: true, text: 'Word', picture: 'QUJD' };
    fetchMock.mockImplementation(async () => json(seen));
    await doOnComputer('{"id":"3","action":"look","value":""}');
    const [, init] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({ ...seen, id: '3' });
    expect(phaseFor('{"action":"look"}')).toBe('Looking at your screen...');
  });

  it('knows the same newest helper as the helper itself', () => {
    expect(clapHelper('http://localhost:8000')).toContain(`\nVERSION = ${NEWEST_HELPER} `);
  });
});
