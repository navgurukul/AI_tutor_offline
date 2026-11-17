import { send } from '../http';

/** The Online/Offline switch, as the backend sees it (GET /api/v2/online). */
export type OnlineStatus = {
  // False when this build has no online model at all: there is nothing to switch.
  switchable: boolean
  // The switch: off, the laptop's model answers every question.
  enabled: boolean
  // The next question will be answered online: switched on, set up, and not paused.
  online: boolean
}

function read(body: Partial<OnlineStatus>): OnlineStatus {
  return {
    switchable: body.switchable === true,
    enabled: body.enabled === true,
    online: body.online === true,
  };
}

export async function getOnlineStatus(): Promise<OnlineStatus> {
  const response = await send('/api/v2/online', { headers: { Accept: 'application/json' } });
  return read(await response.json());
}

/** Switches online answers on or off for this laptop; the backend keeps the choice. */
export async function setOnlineSwitch(enabled: boolean): Promise<OnlineStatus> {
  const response = await send('/api/v2/online', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ enabled }),
  });
  return read(await response.json());
}
