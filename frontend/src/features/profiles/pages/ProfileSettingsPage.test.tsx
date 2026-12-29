// @vitest-environment jsdom

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as updates from '../../../api/endpoints/updates';
import ProfileSettingsPage from './ProfileSettingsPage';

vi.mock('../../../api/endpoints/updates', () => ({
  getUpdatePreference: vi.fn(),
  setAutomaticUpdates: vi.fn(),
  checkForUpdates: vi.fn(),
  downloadUpdate: vi.fn(),
}));

const renderPage = () => render(<MemoryRouter><ProfileSettingsPage /></MemoryRouter>);

describe('ProfileSettingsPage', () => {
  beforeEach(() => {
    vi.mocked(updates.getUpdatePreference).mockResolvedValue({ automatic_enabled: true });
    vi.mocked(updates.setAutomaticUpdates).mockImplementation(async (automatic_enabled) => ({ automatic_enabled }));
    vi.mocked(updates.checkForUpdates).mockResolvedValue({ status: 'up_to_date', message: 'MITRA is current' });
    vi.mocked(updates.downloadUpdate).mockResolvedValue({ status: 'downloaded', version: '1.2.3' });
  });

  it('shows automatic updates on by default and persists turning them off', async () => {
    renderPage();
    const toggle = await screen.findByRole('checkbox', { name: 'Automatic Updates' });
    expect(toggle).toBeChecked();
    fireEvent.click(toggle);
    await waitFor(() => expect(updates.setAutomaticUpdates).toHaveBeenCalledWith(false));
    expect(toggle).not.toBeChecked();
  });

  it('keeps manual checks and downloads available while automatic updates are off', async () => {
    vi.mocked(updates.getUpdatePreference).mockResolvedValue({ automatic_enabled: false });
    renderPage();
    await screen.findByRole('checkbox', { name: 'Automatic Updates' });
    fireEvent.click(screen.getByRole('button', { name: 'Check Now' }));
    await waitFor(() => expect(updates.checkForUpdates).toHaveBeenCalledOnce());
    fireEvent.click(screen.getByRole('button', { name: 'Check and Download' }));
    await waitFor(() => expect(updates.downloadUpdate).toHaveBeenCalledOnce());
    expect(await screen.findByText(/version 1\.2\.3/)).toBeInTheDocument();
  });
});
