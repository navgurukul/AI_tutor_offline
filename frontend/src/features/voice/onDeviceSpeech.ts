/*
 * Chrome's on-device speech recognition: the Web Speech API held to `processLocally`, so no audio
 * leaves the laptop. It needs a language pack, which Chrome downloads once and then runs offline.
 * useTranscriber dictates with it when the pack is ready and with the backend's Sherpa otherwise.
 *
 * Two things about Chrome shape this module:
 * - Chrome tells a site the pack is "downloadable", and start() fails, until the site calls
 *   install(): on first use, and again after every Chrome restart, as Chrome reloads the pack at
 *   startup only for Live Caption. For a pack already on the laptop, install() returns within
 *   milliseconds, offline too.
 * - install() needs a click or key press while the pack is "downloadable", and resolves only once
 *   the download has finished (the pack takes 220 MB on disk): under a minute on a fast line, never
 *   on a laptop that stays offline.
 * So the app installs the pack on the student's first click, and no dictation waits for a download.
 *
 * Each language has its own pack and its own instance. English installs for everyone. Hindi installs
 * only for a student who chooses it, and the backend's own Hindi model takes over from it.
 */

export type OnDeviceStatus = 'unsupported' | 'unavailable' | 'downloadable' | 'downloading' | 'available';
export type SpeechEngine = 'webspeech' | 'sherpa';

export interface EngineChoice {
  engine: SpeechEngine;
  /** Why, for the developer log. */
  reason: string;
}

// Chrome has no Indian English pack. It picks packs by language alone, so en-IN would get the en-US
// pack anyway; asking for en-US by name keeps availability, install and recognition on that pack.
export const ON_DEVICE_LANG = 'en-US';
export const HINDI_ON_DEVICE_LANG = 'hi-IN';

// A tap on the mic waits this long for an install it started: enough for a pack already on the
// laptop, far too short for a download, which goes on in the background.
const INSTALL_GRACE_MS = 1_000;
// After a failed install (most likely offline), the mic tries again no sooner than this.
const INSTALL_RETRY_MS = 120_000;
// Failures that are not the recognizer's fault: the pack is missing or not yet allowed for this site,
// or the microphone is refused or absent. Any other failure keeps Sherpa for the rest of the page.
const NOT_RECOGNIZER_FAULTS = new Set(['language-not-supported', 'not-allowed', 'audio-capture']);
const REPORTED_STATUSES: readonly string[] = ['unavailable', 'downloadable', 'downloading', 'available'];

interface RecognitionOptions {
  langs: string[];
  processLocally: boolean;
}

interface RecognitionAlternative {
  readonly transcript: string;
}
interface RecognitionResult {
  readonly length: number;
  readonly [index: number]: RecognitionAlternative;
}
export interface RecognitionResultEvent {
  readonly results: { readonly length: number; readonly [index: number]: RecognitionResult };
}
export interface RecognitionErrorEvent {
  readonly error: string;
}

/** The parts of the browser's SpeechRecognition this app uses. */
export interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  processLocally: boolean;
  unspokenPunctuation?: boolean;
  onstart: (() => void) | null;
  onresult: ((event: RecognitionResultEvent) => void) | null;
  onerror: ((event: RecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

export interface RecognitionConstructor {
  new (): Recognition;
  readonly prototype: object;
  available?: (options: RecognitionOptions) => Promise<string>;
  install?: (options: RecognitionOptions) => Promise<boolean>;
}

/**
 * The browser's recognizer when it can be held to the laptop, or null (Firefox, Safari, older Chrome,
 * tests). Without `processLocally` Chrome would send the audio to Google's servers, so a recognizer
 * that lacks it is never used.
 */
export function onDeviceRecognition(scope: object = globalThis): RecognitionConstructor | null {
  const speechScope = scope as {
    SpeechRecognition?: RecognitionConstructor;
    webkitSpeechRecognition?: RecognitionConstructor;
  };
  const Recognition = speechScope.SpeechRecognition ?? speechScope.webkitSpeechRecognition;
  if (!Recognition || typeof Recognition.available !== 'function') return null;
  return 'processLocally' in Recognition.prototype ? Recognition : null;
}

interface InstallAttempt {
  readonly startedAt: number;
  /** Never rejects. */
  readonly installed: Promise<boolean>;
}

export interface OnDeviceSpeechOptions {
  Recognition: RecognitionConstructor | null;
  /** The language pack this instance looks after. */
  lang?: string;
  now?: () => number;
  installGraceMs?: number;
  installRetryMs?: number;
}

/** Whether the language pack is ready and getting it ready: one per page, for every dictation. */
export class OnDeviceSpeech {
  private readonly Recognition: RecognitionConstructor | null;
  readonly lang: string;
  private readonly now: () => number;
  private readonly installGraceMs: number;
  private readonly installRetryMs: number;
  private installing: InstallAttempt | null = null;
  private installFailedAt: number | null = null;
  // Once an install has failed, the pack is not on the laptop: later installs are downloads.
  private packMissing = false;
  private brokenBy: string | null = null;

  constructor(options: OnDeviceSpeechOptions) {
    this.Recognition = options.Recognition;
    this.lang = options.lang ?? ON_DEVICE_LANG;
    this.now = options.now ?? (() => performance.now());
    this.installGraceMs = options.installGraceMs ?? INSTALL_GRACE_MS;
    this.installRetryMs = options.installRetryMs ?? INSTALL_RETRY_MS;
  }

  /** The pack's state for this site, as Chrome reports it. */
  async status(): Promise<OnDeviceStatus> {
    const Recognition = this.Recognition;
    if (!Recognition?.available) return 'unsupported';
    try {
      const status = await Recognition.available({ langs: [this.lang], processLocally: true });
      return REPORTED_STATUSES.includes(status) ? (status as OnDeviceStatus) : 'unavailable';
    } catch {
      return 'unavailable';
    }
  }

  /**
   * Installs the pack, or joins the install already running. Chrome needs a click or key press when
   * the pack is "downloadable". Null when this browser cannot install, or the last install failed
   * too recently to try again.
   */
  installPack(): InstallAttempt | null {
    if (this.installing) return this.installing;
    const Recognition = this.Recognition;
    if (!Recognition?.install) return null;
    if (this.installFailedAt !== null && this.now() - this.installFailedAt < this.installRetryMs) {
      return null;
    }
    let request: Promise<boolean>;
    try {
      request = Recognition.install({ langs: [this.lang], processLocally: true });
    } catch (error) {
      request = Promise.reject(error);
    }
    const attempt: InstallAttempt = {
      startedAt: this.now(),
      installed: request
        .then(
          (installed) => (installed === true ? 'installed' : 'failed'),
          // Refused for want of a click: nothing was tried, so the next click may try at once.
          (error: unknown) =>
            error instanceof DOMException && error.name === 'NotAllowedError' ? 'refused' : 'failed',
        )
        .then((outcome) => {
          if (this.installing === attempt) this.installing = null;
          if (outcome === 'failed') {
            this.installFailedAt = this.now();
            this.packMissing = true;
          } else if (outcome === 'installed') {
            this.installFailedAt = null;
          }
          return outcome === 'installed';
        }),
    };
    this.installing = attempt;
    return attempt;
  }

  /** The engine for a dictation the student has just asked for. Call it from the tap on the mic. */
  async chooseEngine(): Promise<EngineChoice> {
    if (!this.Recognition) {
      return { engine: 'sherpa', reason: 'no on-device Web Speech in this browser' };
    }
    if (this.brokenBy) {
      return { engine: 'sherpa', reason: `Web Speech failed earlier on this page (${this.brokenBy})` };
    }
    const status = await this.status();
    if (status === 'available') return { engine: 'webspeech', reason: 'language pack installed' };
    if (status !== 'downloadable' && status !== 'downloading') {
      return { engine: 'sherpa', reason: `on-device Web Speech is ${status}` };
    }
    const attempt = this.installPack();
    // Worth a short wait only while the pack may already be on the laptop.
    if (attempt && status === 'downloadable' && !this.packMissing) {
      const waitMs = attempt.startedAt + this.installGraceMs - this.now();
      if (waitMs > 0 && (await settlesTrue(attempt.installed, waitMs))) {
        return { engine: 'webspeech', reason: 'language pack installed just now' };
      }
    }
    return {
      engine: 'sherpa',
      reason: this.installing
        ? 'language pack downloading'
        : this.packMissing
          ? 'language pack could not be downloaded'
          : 'language pack not installed',
    };
  }

  /** The failure that sent the rest of this page's dictations to Sherpa, or null. */
  get disabledBy(): string | null {
    return this.brokenBy;
  }

  /**
   * Web Speech failed during a dictation. A missing pack or a refused microphone shows up again in
   * the next check; any other failure sends the rest of this page's dictations to Sherpa.
   */
  reportFailure(reason: string): void {
    if (!NOT_RECOGNIZER_FAULTS.has(reason)) this.brokenBy = reason;
  }

  /**
   * Run once when the app opens. Checks the pack and, when it needs installing, installs it on the
   * student's first click or key press, so it is ready by their first tap on the mic. When the
   * laptop comes online, a failed install tries again on the next click.
   */
  prepare(target: EventTarget = window, hasActivation: () => boolean = userActivationIsActive): () => void {
    if (!this.Recognition) return () => undefined;
    let armed = false;
    let disposed = false;
    const onInteraction = () => {
      // Escape, modifier keys and the like are not gestures to Chrome: wait for one that is.
      if (!hasActivation()) return;
      disarm();
      void this.installPack()?.installed.then((installed) => {
        // Refused rather than failed (the gesture had run out, say): try on the next one.
        if (!installed && this.installFailedAt === null) arm();
      });
    };
    // Captured, so a click the page stops still counts. The options object, not `true`: Node's
    // EventTarget, which the tests run on, does not remove a listener by a bare `true`.
    const capture = { capture: true };
    const arm = () => {
      if (armed || disposed) return;
      armed = true;
      target.addEventListener('click', onInteraction, capture);
      target.addEventListener('keydown', onInteraction, capture);
    };
    const disarm = () => {
      if (!armed) return;
      armed = false;
      target.removeEventListener('click', onInteraction, capture);
      target.removeEventListener('keydown', onInteraction, capture);
    };
    const check = async () => {
      const status = await this.status();
      if (disposed) return;
      // A download already running needs no click; joining it tells us when the pack is in.
      if (status === 'downloading') this.installPack();
      else if (status === 'downloadable') arm();
    };
    const onOnline = () => {
      this.installFailedAt = null;
      void check();
    };
    target.addEventListener('online', onOnline);
    void check();
    return () => {
      disposed = true;
      disarm();
      target.removeEventListener('online', onOnline);
    };
  }
}

function userActivationIsActive(): boolean {
  return typeof navigator === 'undefined' || !navigator.userActivation || navigator.userActivation.isActive;
}

function settlesTrue(promise: Promise<boolean>, timeoutMs: number): Promise<boolean> {
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(false), timeoutMs);
    void promise.then((value) => {
      clearTimeout(timer);
      resolve(value);
    });
  });
}

/** The app's one instance per language, for the browser it runs in. */
export const onDeviceSpeech = new OnDeviceSpeech({ Recognition: onDeviceRecognition() });
export const hindiOnDeviceSpeech = new OnDeviceSpeech({
  Recognition: onDeviceRecognition(),
  lang: HINDI_ON_DEVICE_LANG,
});
