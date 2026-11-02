import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  OnDeviceSpeech,
  onDeviceRecognition,
  type EngineChoice,
  type RecognitionConstructor,
} from './onDeviceSpeech';

type Options = { langs: string[]; processLocally: boolean };

// Chrome's attributes live on the prototype, which is where the module looks for processLocally.
class LocalRecognizer {
  #processLocally = false;
  get processLocally() {
    return this.#processLocally;
  }
  set processLocally(value: boolean) {
    this.#processLocally = value;
  }
}

function recognizer(
  available: (options: Options) => Promise<string>,
  install?: (options: Options) => Promise<boolean>,
): RecognitionConstructor {
  class Recognizer extends LocalRecognizer {
    static available = available;
    static install = install;
  }
  return Recognizer as unknown as RecognitionConstructor;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((accept) => {
    resolve = accept;
  });
  return { promise, resolve };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const onDevice = { langs: ['en-US'], processLocally: true };

describe('onDeviceRecognition', () => {
  it('uses only a recognizer that can be held to the laptop', () => {
    const OnDevice = recognizer(async () => 'available');
    class CloudOnly {
      static available = async () => 'available';
    }
    class NoAvailabilityCheck extends LocalRecognizer {}

    expect(onDeviceRecognition({})).toBeNull();
    expect(onDeviceRecognition({ SpeechRecognition: CloudOnly })).toBeNull();
    expect(onDeviceRecognition({ webkitSpeechRecognition: NoAvailabilityCheck })).toBeNull();
    expect(onDeviceRecognition({ webkitSpeechRecognition: OnDevice })).toBe(OnDevice);
    expect(onDeviceRecognition({ SpeechRecognition: OnDevice, webkitSpeechRecognition: CloudOnly }))
      .toBe(OnDevice);
  });
});

describe('OnDeviceSpeech.chooseEngine', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  const create = (Recognition: RecognitionConstructor | null) =>
    new OnDeviceSpeech({ Recognition, now: () => Date.now() });

  it('keeps every dictation on Sherpa where the browser has no on-device recognizer', async () => {
    await expect(create(null).chooseEngine()).resolves.toMatchObject({ engine: 'sherpa' });
  });

  it('uses Web Speech when the en-US pack is installed, asking for on-device processing', async () => {
    const available = vi.fn(async () => 'available');
    const install = vi.fn(async () => true);

    await expect(create(recognizer(available, install)).chooseEngine())
      .resolves.toMatchObject({ engine: 'webspeech' });
    expect(available).toHaveBeenCalledWith(onDevice);
    expect(install).not.toHaveBeenCalled();
  });

  it('keeps Sherpa where Chrome has no pack, or its check fails, without installing', async () => {
    const install = vi.fn(async () => true);

    await expect(create(recognizer(async () => 'unavailable', install)).chooseEngine())
      .resolves.toMatchObject({ engine: 'sherpa' });
    await expect(create(recognizer(() => Promise.reject(new TypeError('no')), install)).chooseEngine())
      .resolves.toMatchObject({ engine: 'sherpa' });
    expect(install).not.toHaveBeenCalled();
  });

  it('installs a "downloadable" pack from the tap and dictates with it when it was on the laptop', async () => {
    let status = 'downloadable';
    const install = vi.fn(async () => {
      status = 'available';
      return true;
    });
    const speech = create(recognizer(async () => status, install));

    await expect(speech.chooseEngine()).resolves.toMatchObject({ engine: 'webspeech' });
    expect(install).toHaveBeenCalledWith(onDevice);
    await expect(speech.chooseEngine()).resolves.toMatchObject({ engine: 'webspeech' });
    expect(install).toHaveBeenCalledTimes(1);
  });

  it('never holds a dictation for a download, and the next tap joins the one running', async () => {
    let status = 'downloadable';
    const download = deferred<boolean>();
    const install = vi.fn(() => {
      status = 'downloading';
      return download.promise;
    });
    const speech = create(recognizer(async () => status, install));

    const first = speech.chooseEngine();
    await vi.advanceTimersByTimeAsync(1_000);
    await expect(first).resolves.toEqual({ engine: 'sherpa', reason: 'language pack downloading' });

    // With fake timers, a tap that waited would never resolve.
    await expect(speech.chooseEngine()).resolves.toMatchObject({ engine: 'sherpa' });
    expect(install).toHaveBeenCalledTimes(1);

    status = 'available';
    download.resolve(true);
    await expect(speech.chooseEngine()).resolves.toMatchObject({ engine: 'webspeech' });
  });

  it('does not wait for a download that another tab started', async () => {
    const install = vi.fn(() => new Promise<boolean>(() => undefined));
    const speech = create(recognizer(async () => 'downloading', install));

    let choice: EngineChoice | undefined;
    void speech.chooseEngine().then((value) => {
      choice = value;
    });
    // Short of the grace a waiting tap would take.
    await vi.advanceTimersByTimeAsync(999);
    expect(choice).toEqual({ engine: 'sherpa', reason: 'language pack downloading' });
    expect(install).toHaveBeenCalledTimes(1);
  });

  it('retries a failed install two minutes later at the earliest, and without waiting', async () => {
    const install = vi
      .fn<(options: Options) => Promise<boolean>>()
      .mockResolvedValueOnce(false)
      .mockReturnValue(new Promise<boolean>(() => undefined));
    const speech = create(recognizer(async () => 'downloadable', install));

    await expect(speech.chooseEngine())
      .resolves.toEqual({ engine: 'sherpa', reason: 'language pack could not be downloaded' });
    await vi.advanceTimersByTimeAsync(60_000);
    await expect(speech.chooseEngine()).resolves.toMatchObject({ engine: 'sherpa' });
    expect(install).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(60_000);
    // The pack is known to be missing, so the retry is a download: the tap does not wait for it.
    let choice: EngineChoice | undefined;
    void speech.chooseEngine().then((value) => {
      choice = value;
    });
    await vi.advanceTimersByTimeAsync(999);
    expect(choice).toEqual({ engine: 'sherpa', reason: 'language pack downloading' });
    expect(install).toHaveBeenCalledTimes(2);
  });

  it('drops Web Speech for the page after a recognizer fault, but not for a missing pack', async () => {
    const available = vi.fn(async () => 'available');
    const speech = create(recognizer(available));

    speech.reportFailure('language-not-supported');
    speech.reportFailure('not-allowed');
    await expect(speech.chooseEngine()).resolves.toMatchObject({ engine: 'webspeech' });

    speech.reportFailure('aborted');
    await expect(speech.chooseEngine()).resolves.toMatchObject({ engine: 'sherpa' });
    expect(available).toHaveBeenCalledTimes(1);
  });
});

describe('OnDeviceSpeech.prepare', () => {
  it('installs a "downloadable" pack on the first click or key press that is a gesture', async () => {
    const install = vi.fn(async () => true);
    const speech = new OnDeviceSpeech({ Recognition: recognizer(async () => 'downloadable', install) });
    const page = new EventTarget();
    let gesture = false;
    const dispose = speech.prepare(page, () => gesture);
    await flush();

    page.dispatchEvent(new Event('keydown'));
    expect(install).not.toHaveBeenCalled();

    gesture = true;
    page.dispatchEvent(new Event('click'));
    page.dispatchEvent(new Event('click'));
    expect(install).toHaveBeenCalledTimes(1);
    expect(install).toHaveBeenCalledWith(onDevice);
    dispose();
  });

  it('joins a download that is already running without waiting for a click', async () => {
    const install = vi.fn(async () => true);
    const speech = new OnDeviceSpeech({ Recognition: recognizer(async () => 'downloading', install) });

    speech.prepare(new EventTarget(), () => false);
    await flush();
    expect(install).toHaveBeenCalledTimes(1);
  });

  it('installs nothing when the pack is ready or Chrome has none', async () => {
    for (const status of ['available', 'unavailable']) {
      const install = vi.fn(async () => true);
      const page = new EventTarget();
      new OnDeviceSpeech({ Recognition: recognizer(async () => status, install) }).prepare(page, () => true);
      await flush();

      page.dispatchEvent(new Event('click'));
      expect(install).not.toHaveBeenCalled();
    }
  });

  it('tries again on the next click when Chrome refused the install for want of a gesture', async () => {
    const install = vi
      .fn<(options: Options) => Promise<boolean>>()
      .mockRejectedValueOnce(new DOMException('Requires handling a user gesture.', 'NotAllowedError'))
      .mockResolvedValue(true);
    const speech = new OnDeviceSpeech({ Recognition: recognizer(async () => 'downloadable', install) });
    const page = new EventTarget();
    speech.prepare(page, () => true);
    await flush();

    page.dispatchEvent(new Event('click'));
    await flush();
    page.dispatchEvent(new Event('click'));
    expect(install).toHaveBeenCalledTimes(2);
  });

  it('retries a failed install on the first click after the laptop comes online', async () => {
    const install = vi.fn(async () => false);
    const speech = new OnDeviceSpeech({ Recognition: recognizer(async () => 'downloadable', install) });
    const page = new EventTarget();
    speech.prepare(page, () => true);
    await flush();

    page.dispatchEvent(new Event('click'));
    await flush();
    page.dispatchEvent(new Event('click'));
    expect(install).toHaveBeenCalledTimes(1);

    page.dispatchEvent(new Event('online'));
    await flush();
    page.dispatchEvent(new Event('click'));
    expect(install).toHaveBeenCalledTimes(2);
  });

  it('asks for and installs the language pack it looks after', async () => {
    const asked: string[] = [];
    const installed: string[] = [];
    const Recognition = recognizer(
      async ({ langs }) => {
        asked.push(...langs);
        return 'downloadable';
      },
      async ({ langs }) => {
        installed.push(...langs);
        return true;
      },
    );
    const hindi = new OnDeviceSpeech({ Recognition, lang: 'hi-IN' });

    await hindi.status();
    await hindi.installPack()?.installed;

    expect(asked).toEqual(['hi-IN']);
    expect(installed).toEqual(['hi-IN']);
  });

  it('keeps each language to its own pack, so Hindi failing leaves English alone', async () => {
    const Recognition = recognizer(async () => 'available');
    const english = new OnDeviceSpeech({ Recognition });
    const hindi = new OnDeviceSpeech({ Recognition, lang: 'hi-IN' });

    hindi.reportFailure('network');

    expect(hindi.disabledBy).toBe('network');
    await expect(english.chooseEngine()).resolves.toMatchObject({ engine: 'webspeech' });
    await expect(hindi.chooseEngine()).resolves.toMatchObject({ engine: 'sherpa' });
  });
});
