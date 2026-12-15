import { act, type ReactElement } from 'react';
import type { Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import PracticeCard, { selfCheckNote } from './PracticeCard';

type Listener = (event: unknown) => void;

class FakeNode {
  nodeType: number;
  nodeName: string;
  ownerDocument: FakeDocument;
  parentNode: FakeNode | null = null;
  childNodes: FakeNode[] = [];
  nodeValue = '';

  constructor(nodeType: number, nodeName: string, ownerDocument: FakeDocument) {
    this.nodeType = nodeType;
    this.nodeName = nodeName;
    this.ownerDocument = ownerDocument;
  }

  get firstChild(): FakeNode | null {
    return this.childNodes[0] ?? null;
  }

  get lastChild(): FakeNode | null {
    return this.childNodes[this.childNodes.length - 1] ?? null;
  }

  get previousSibling(): FakeNode | null {
    if (!this.parentNode) return null;
    const idx = this.parentNode.childNodes.indexOf(this);
    return idx > 0 ? (this.parentNode.childNodes[idx - 1] ?? null) : null;
  }

  get nextSibling(): FakeNode | null {
    if (!this.parentNode) return null;
    const idx = this.parentNode.childNodes.indexOf(this);
    return idx >= 0 && idx < this.parentNode.childNodes.length - 1
      ? (this.parentNode.childNodes[idx + 1] ?? null)
      : null;
  }

  set textContent(value: string) {
    this.childNodes = value
      ? [new FakeText(value, this.ownerDocument)]
      : [];
    if (this.childNodes[0]) this.childNodes[0].parentNode = this;
  }

  get textContent(): string {
    return this.childNodes.map((child) => child.textContent).join('');
  }

  appendChild<T extends FakeNode>(child: T): T {
    return this.insertBefore(child, null);
  }

  insertBefore<T extends FakeNode>(child: T, before: FakeNode | null): T {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    if (!before) {
      this.childNodes.push(child);
    } else {
      const idx = this.childNodes.indexOf(before);
      if (idx === -1) this.childNodes.push(child);
      else this.childNodes.splice(idx, 0, child);
    }
    return child;
  }

  removeChild<T extends FakeNode>(child: T): T {
    const idx = this.childNodes.indexOf(child);
    if (idx !== -1) this.childNodes.splice(idx, 1);
    child.parentNode = null;
    return child;
  }
}

class FakeText extends FakeNode {
  constructor(text: string, doc: FakeDocument) {
    super(3, '#text', doc);
    this.nodeValue = text;
  }

  override get textContent(): string {
    return this.nodeValue;
  }

  override set textContent(value: string) {
    this.nodeValue = value;
  }
}

class FakeComment extends FakeNode {
  constructor(text: string, doc: FakeDocument) {
    super(8, '#comment', doc);
    this.nodeValue = text;
  }
}

class FakeElement extends FakeNode {
  tagName: string;
  attributes = new Map<string, string>();
  listeners = new Map<string, Set<Listener>>();
  style: Record<string, string> = {};
  private _value = '';
  disabled = false;
  readOnly = false;
  type = '';
  scrollIntoView: (arg?: unknown) => void;

  constructor(tagName: string, doc: FakeDocument, onScrollIntoView: (arg?: unknown) => void) {
    super(1, tagName.toUpperCase(), doc);
    this.tagName = tagName.toUpperCase();
    this.scrollIntoView = onScrollIntoView;
  }

  get value(): string {
    return this._value;
  }

  set value(next: string) {
    this._value = next;
  }

  setAttribute(name: string, value: string): void {
    this.attributes.set(name, String(value));
  }

  getAttribute(name: string): string | null {
    return this.attributes.get(name) ?? null;
  }

  removeAttribute(name: string): void {
    this.attributes.delete(name);
  }

  addEventListener(type: string, listener: Listener): void {
    const set = this.listeners.get(type) ?? new Set<Listener>();
    set.add(listener);
    this.listeners.set(type, set);
  }

  removeEventListener(type: string, listener: Listener): void {
    this.listeners.get(type)?.delete(listener);
  }

  dispatchEvent(event: { type: string; target?: unknown; currentTarget?: unknown; preventDefault?: () => void }): boolean {
    event.target ??= this;
    for (const listener of this.listeners.get(event.type) ?? []) {
      event.currentTarget = this;
      listener(event);
    }
    if (this.parentNode instanceof FakeElement) {
      this.parentNode.dispatchEvent(event);
    } else if (this.ownerDocument) {
      for (const listener of this.ownerDocument.listeners.get(event.type) ?? []) {
        event.currentTarget = this.ownerDocument;
        listener(event);
      }
    }
    return true;
  }

  focus(): void {
    this.ownerDocument.activeElement = this;
  }

  setSelectionRange(): void {}

  findAll(predicate: (el: FakeElement) => boolean): FakeElement[] {
    const matches: FakeElement[] = [];
    if (predicate(this)) matches.push(this);
    for (const child of this.childNodes) {
      if (child instanceof FakeElement) {
        matches.push(...child.findAll(predicate));
      }
    }
    return matches;
  }
}

class FakeDocument extends FakeNode {
  activeElement: FakeElement | null = null;
  body: FakeElement;
  defaultView: unknown = null;
  oninput: unknown = null;
  listeners = new Map<string, Set<Listener>>();
  scrollIntoViewMock: (arg?: unknown) => void;

  constructor(scrollIntoViewMock: (arg?: unknown) => void) {
    super(9, '#document', undefined as unknown as FakeDocument);
    this.ownerDocument = this;
    this.scrollIntoViewMock = scrollIntoViewMock;
    this.body = new FakeElement('body', this, scrollIntoViewMock);
  }

  createElement(tag: string): FakeElement {
    return new FakeElement(tag, this, this.scrollIntoViewMock);
  }

  createElementNS(_ns: string, tag: string): FakeElement {
    return new FakeElement(tag, this, this.scrollIntoViewMock);
  }

  createTextNode(text: string): FakeText {
    return new FakeText(text, this);
  }

  createComment(text: string): FakeComment {
    return new FakeComment(text, this);
  }

  addEventListener(type: string, listener: Listener): void {
    const set = this.listeners.get(type) ?? new Set<Listener>();
    set.add(listener);
    this.listeners.set(type, set);
  }

  removeEventListener(type: string, listener: Listener): void {
    this.listeners.get(type)?.delete(listener);
  }
}

async function setupFakeDom() {
  class FakeIFrameElement {}
  const scrollIntoViewMock = vi.fn();
  const doc = new FakeDocument(scrollIntoViewMock);
  const container = doc.createElement('div');
  doc.body.appendChild(container);
  doc.activeElement = doc.body;

  const fakeWindow = {
    document: doc,
    setTimeout,
    clearTimeout,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    HTMLIFrameElement: FakeIFrameElement,
    HTMLTextAreaElement: FakeElement,
    HTMLElement: FakeElement,
    Element: FakeElement,
  };
  doc.defaultView = fakeWindow;

  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('document', doc);
  vi.stubGlobal('window', fakeWindow);
  vi.stubGlobal('HTMLIFrameElement', FakeIFrameElement);
  vi.stubGlobal('HTMLTextAreaElement', FakeElement);
  vi.stubGlobal('HTMLElement', FakeElement);
  vi.stubGlobal('Element', FakeElement);
  vi.stubGlobal('Node', FakeNode);

  const { createRoot } = await import('react-dom/client');

  let root: Root | null = null;
  const render = async (element: ReactElement) => {
    await act(async () => {
      root ??= createRoot(container as unknown as Element);
      root.render(element);
    });
  };
  const unmount = async () => {
    await act(async () => {
      root?.unmount();
    });
  };

  return { container, scrollIntoViewMock, render, unmount };
}

describe('PracticeCard', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('scrolls a newly mounted active-turn card into view once and does not scroll collapsed historical cards', async () => {
    const activeDom = await setupFakeDom();
    const baseProps = {
      question: 'Does combustion need oxygen?',
      onAnswer: async () => ({ right: false, answer: null, attempt_id: 'att-1' }),
      onExplain: vi.fn(),
      onSelfCheck: vi.fn(),
      onHint: async () => ({ hint: null, source: null }),
    };

    await activeDom.render(<PracticeCard {...baseProps} isActiveTurn={true} busy={false} />);
    expect(activeDom.scrollIntoViewMock).toHaveBeenCalledTimes(1);
    expect(activeDom.scrollIntoViewMock).toHaveBeenCalledWith({
      block: 'nearest',
      behavior: 'smooth',
    });

    // Re-rendering the active card does not trigger another mount scroll.
    await activeDom.render(<PracticeCard {...baseProps} isActiveTurn={true} busy={true} />);
    await activeDom.render(<PracticeCard {...baseProps} isActiveTurn={true} busy={false} />);
    expect(activeDom.scrollIntoViewMock).toHaveBeenCalledTimes(1);
    await activeDom.unmount();

    // Historical cards that mount collapsed never call scrollIntoView.
    const historicalDom = await setupFakeDom();
    await historicalDom.render(<PracticeCard {...baseProps} isActiveTurn={false} />);
    expect(historicalDom.scrollIntoViewMock).not.toHaveBeenCalled();

    // Expanding a historical card manually also does not trigger initial mount scroll.
    const collapsedBtn = historicalDom.container.findAll((el) => el.tagName === 'BUTTON')[0];
    expect(collapsedBtn).toBeDefined();
    expect(collapsedBtn!.getAttribute('aria-expanded')).toBe('false');
    await act(async () => {
      collapsedBtn!.dispatchEvent({ type: 'click', preventDefault: () => {} });
    });
    expect(historicalDom.container.findAll((el) => el.tagName === 'TEXTAREA')).toHaveLength(1);
    expect(historicalDom.scrollIntoViewMock).not.toHaveBeenCalled();
    await historicalDom.unmount();
  });

  it('keeps PracticeCard expanded while waiting for tutor explanation even if isActiveTurn flips false', async () => {
    const dom = await setupFakeDom();
    const onExplain = vi.fn();
    let resolveAnswer!: (value: { right: boolean; answer: string | null; attempt_id: string | null }) => void;
    const onAnswer = vi.fn(
      () =>
        new Promise<{ right: boolean; answer: string | null; attempt_id: string | null }>((resolve) => {
          resolveAnswer = resolve;
        }),
    );

    const props = {
      question: 'Does combustion need oxygen?',
      onAnswer,
      onExplain,
      onSelfCheck: vi.fn(),
      onHint: async () => ({ hint: null, source: null }),
    };

    await dom.render(<PracticeCard {...props} isActiveTurn={true} />);

    const textarea = dom.container.findAll((el) => el.tagName === 'TEXTAREA')[0];
    const form = dom.container.findAll((el) => el.tagName === 'FORM')[0];
    expect(textarea).toBeDefined();
    expect(form).toBeDefined();

    await act(async () => {
      const valueSetter = Object.getOwnPropertyDescriptor(FakeElement.prototype, 'value')!.set!;
      valueSetter.call(textarea!, 'Yes, burning needs oxygen');
      textarea!.dispatchEvent({ type: 'input', target: textarea });
    });
    await act(async () => {
      form!.dispatchEvent({ type: 'submit', preventDefault: () => {} });
    });

    expect(dom.container.textContent).toContain('Looking at your answer…');

    await act(async () => {
      resolveAnswer({ right: false, answer: null, attempt_id: 'attempt-1' });
    });

    expect(onExplain).toHaveBeenCalledWith('Yes, burning needs oxygen', 'attempt-1');
    // The explanation is written inside the card now (#85), not below it.
    expect(dom.container.textContent).toContain('Your answer is saved. Writing the right answer here...');

    // Even when onExplain appends a follow-up turn and marks this turn non-active, keep it expanded.
    await dom.render(<PracticeCard {...props} isActiveTurn={false} busy={true} />);
    const collapseButtonWhilePending = dom.container.findAll(
      (el) => el.tagName === 'BUTTON' && el.getAttribute('aria-label') === 'Collapse Your turn',
    );
    expect(collapseButtonWhilePending).toHaveLength(1);
    expect(collapseButtonWhilePending[0]!.getAttribute('aria-expanded')).toBe('true');
    expect(dom.container.textContent).toContain('Your answer is saved. Writing the right answer here...');

    // Once the explanation finishes, the card still remains expanded with the student's answer.
    await dom.render(<PracticeCard {...props} isActiveTurn={false} busy={false} />);
    expect(dom.container.textContent).toContain('Yes, burning needs oxygen');
    expect(dom.container.textContent).not.toContain('Writing the right answer here...');
    expect(
      dom.container.findAll(
        (el) => el.tagName === 'BUTTON' && el.getAttribute('aria-label') === 'Collapse Your turn',
      )[0]!.getAttribute('aria-expanded'),
    ).toBe('true');
    await dom.unmount();
  });

  it('shows Make It Simpler when tapping I missed something while offline, and renders saved self-check on reload without explanation', async () => {
    const dom = await setupFakeDom();
    const baseProps = {
      question: 'Does combustion need oxygen?',
      onAnswer: async () => ({ right: false, answer: 'Yes, oxygen.', attempt_id: 'att-1' }),
      onExplain: vi.fn(),
      onSelfCheck: vi.fn(),
      onHint: async () => ({ hint: null, source: null }),
    };

    await dom.render(<PracticeCard {...baseProps} isActiveTurn={true} offline={true} />);
    const textarea = dom.container.findAll((el) => el.tagName === 'TEXTAREA')[0]!;
    const form = dom.container.findAll((el) => el.tagName === 'FORM')[0]!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(FakeElement.prototype, 'value')!.set!.call(textarea, 'yes');
      textarea.dispatchEvent({ type: 'input', target: textarea });
    });
    await act(async () => {
      form.dispatchEvent({ type: 'submit', preventDefault: () => {} });
    });

    const missedBtn = dom.container.findAll(
      (el) => el.tagName === 'BUTTON' && el.textContent.includes('I missed something'),
    )[0];
    expect(missedBtn).toBeDefined();
    await act(async () => {
      missedBtn!.dispatchEvent({ type: 'click', preventDefault: () => {} });
    });

    expect(dom.container.textContent).toContain('Make It Simpler');
    expect(dom.container.textContent).not.toContain('Explain another way');

    // Reloaded card with saved self-check but no explanation text must not show Writing...
    await dom.render(
      <PracticeCard
        {...baseProps}
        isActiveTurn={true}
        offline={true}
        explanation={{ reply: 'yes', text: '', streaming: false, attemptId: 'att-2', selfCheck: 'missed' }}
      />,
    );
    expect(dom.container.textContent).toContain('Make It Simpler');
    expect(dom.container.textContent).not.toContain('Writing the right answer here...');
    await dom.unmount();
  });
});

describe('selfCheckNote', () => {
  it('says the answer is saved in My practice only when the attempt was saved, and adjusts label when offline', () => {
    expect(selfCheckNote(true, true)).toContain('saved in My practice');
    expect(selfCheckNote(false, true)).toContain('Saved in My practice');
    expect(selfCheckNote(false, true, false)).toContain('Explain another way');
    expect(selfCheckNote(false, true, true)).toContain('Make It Simpler');
    expect(selfCheckNote(false, true, true)).not.toContain('Explain another way');
    expect(selfCheckNote(true, false)).not.toMatch(/saved/i);
    expect(selfCheckNote(false, false)).not.toMatch(/saved/i);
  });
});
