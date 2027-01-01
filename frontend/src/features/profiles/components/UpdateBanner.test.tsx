// @vitest-environment jsdom
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import ProfilePickerPage from '../pages/ProfilePickerPage';
import UpdateBanner, { UPDATE_POLL_MS } from './UpdateBanner';

// The Update now banner (#149): shown on the profile picker when the updater has a version
// ready, and Update now asks the backend to restart on it.

vi.mock('../profileStore', () => ({
  useProfileStore: () => ({ profiles: [], setActiveProfile: vi.fn() }),
}));
vi.mock('../../../shared/hooks/useSay', () => ({ useSay: () => () => {}, default: () => () => {} }));

type Answer = { status: number; body?: unknown };

/** A backend whose update status is `state` (or `now.state`, which a test may change); records
 *  every request. */
function backend(state: string, apply: Answer = { status: 202 }, now = { state }) {
  const fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    const reply = ({ status, body }: Answer) =>
      new Response(body === undefined ? null : JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
      });
    if (path === '/api/v2/updates/apply' && init?.method === 'POST') return reply(apply);
    if (path === '/api/v2/updates') return reply({ status: 200, body: { state: now.state, version: '1.1.0' } });
    return reply({ status: 404, body: { code: 'NOT_FOUND', detail: 'Not found' } });
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

const applied = (fetchMock: ReturnType<typeof backend>) =>
  fetchMock.mock.calls.filter(([path, init]) => path === '/api/v2/updates/apply' && init?.method === 'POST');

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('UpdateBanner', () => {
  it('says a new version is ready, with Update now, when the update is ready', async () => {
    backend('ready');
    render(<UpdateBanner />);

    expect(await screen.findByText('A new version of MITRA is ready')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Update now' })).toBeTruthy();
  });

  it.each(['idle', 'checking', 'downloading', 'failed'])('shows nothing while %s', async (state) => {
    const fetchMock = backend(state);
    const { container } = render(<UpdateBanner />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/v2/updates', expect.anything()));
    expect(container.innerHTML).toBe('');
  });

  it('Update now posts apply and says MITRA is restarting', async () => {
    const fetchMock = backend('ready');
    render(<UpdateBanner />);

    await userEvent.click(await screen.findByRole('button', { name: 'Update now' }));

    expect(applied(fetchMock)).toHaveLength(1);
    expect(await screen.findByText(/MITRA is restarting with the new version/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Update now' })).toBeNull();
  });

  it('goes away when the update is no longer ready (409)', async () => {
    const now = { state: 'ready' };
    const notReady = { code: 'UPDATE_NOT_READY', detail: 'There is no new version of MITRA ready.' };
    const fetchMock = backend('ready', { status: 409, body: notReady }, now);
    render(<UpdateBanner />);
    const button = await screen.findByRole('button', { name: 'Update now' });
    now.state = 'idle'; // the updater dropped it meanwhile

    await userEvent.click(button);

    expect(applied(fetchMock)).toHaveLength(1);
    await waitFor(() => expect(screen.queryByText(/MITRA is restarting/)).toBeNull());
    expect(screen.queryByText('A new version of MITRA is ready')).toBeNull();
  });
});

describe('UpdateBanner over time', () => {
  afterEach(() => vi.useRealTimers());

  it('appears when a download finishes while the picker is open', async () => {
    vi.useFakeTimers();
    const now = { state: 'downloading' };
    backend('downloading', { status: 202 }, now);
    render(<UpdateBanner />);
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.queryByText('A new version of MITRA is ready')).toBeNull();

    now.state = 'ready';
    await act(() => vi.advanceTimersByTimeAsync(UPDATE_POLL_MS));

    expect(screen.getByText('A new version of MITRA is ready')).toBeTruthy();
  });

  it('offers Update now again when apply fails and the update is still ready', async () => {
    const fetchMock = backend('ready', { status: 500, body: { code: 'INTERNAL', detail: 'x' } });
    render(<UpdateBanner />);

    await userEvent.click(await screen.findByRole('button', { name: 'Update now' }));

    expect(await screen.findByRole('button', { name: 'Update now' })).toBeTruthy();
    expect(applied(fetchMock)).toHaveLength(1);
  });
});

describe('a restart that never came', () => {
  it.each([
    ['ready', 'brings Update now back'],
    ['idle', 'hides the banner'],
  ])('after about 2 minutes, %s %s', async (state) => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const now = { state: 'ready' };
      backend('ready', { status: 202 }, now);
      render(<UpdateBanner />);
      await userEvent.click(await screen.findByRole('button', { name: 'Update now' }));
      now.state = state;

      await vi.advanceTimersByTimeAsync(UPDATE_POLL_MS); // asked again within the wait: no change
      expect(screen.getByText(/MITRA is restarting/)).toBeTruthy();
      await vi.advanceTimersByTimeAsync(2 * UPDATE_POLL_MS);

      await waitFor(() => expect(screen.queryByText(/MITRA is restarting/)).toBeNull());
      expect(screen.queryByRole('button', { name: 'Update now' }) !== null).toBe(state === 'ready');
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('where the banner appears', () => {
  it('is on the profile picker when an update is ready', async () => {
    backend('ready');
    render(
      <MemoryRouter>
        <ProfilePickerPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText('A new version of MITRA is ready')).toBeTruthy();
  });

  it('is used by the profile picker only, so never inside a lesson', () => {
    const sources = import.meta.glob(['/src/**/*.tsx', '!/src/**/*.test.tsx'], {
      query: '?raw',
      import: 'default',
      eager: true,
    });
    const users = Object.entries(sources)
      .filter(([, text]) => /import UpdateBanner\b/.test(String(text)))
      .map(([path]) => path);

    expect(users).toEqual(['/src/features/profiles/pages/ProfilePickerPage.tsx']);
  });
});
