import { afterEach, expect, it, vi } from 'vitest';
import { request } from './api.js';

afterEach(() => vi.unstubAllGlobals());
it.each([[413, '1 MiB'], [429, 'Request limit'], [422, 'invalid or unsupported'], [500, 'could not complete']])('handles HTTP %s without echoing server input', async (status, expected) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status }));
  await expect(request('/analyze')).rejects.toThrow(expected);
});
it('sends only the selected API input and no browser credentials', async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'ok' }) });
  vi.stubGlobal('fetch', fetch);
  expect(await request('/health')).toEqual({ status: 'ok' });
  expect(fetch.mock.calls[0][1].credentials).toBeUndefined();
});
it('reports network failure', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network')));
  await expect(request('/health')).rejects.toThrow('Cannot reach the API');
});
