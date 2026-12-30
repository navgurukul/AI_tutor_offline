// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mockTranscriber = {
  status: 'idle' as 'idle' | 'starting' | 'listening' | 'stopping',
  error: null as string | null,
  level: 0,
  start: vi.fn(),
  stop: vi.fn(),
  cancel: vi.fn(),
};

vi.mock('../voice/useTranscriber', () => ({
  useTranscriber: () => mockTranscriber,
}));

import PracticeCard from './PracticeCard';

beforeEach(() => {
  mockTranscriber.status = 'idle';
  mockTranscriber.error = null;
});

afterEach(cleanup);

function makeProps(overrides: Partial<Parameters<typeof PracticeCard>[0]> = {}) {
  return {
    question: 'What is the electric flux?',
    onAnswer: vi.fn(async () => ({ right: false, answer: '5.65 × 10⁵ N·m²/C', attempt_id: 'att-1' })),
    onExplain: vi.fn(),
    onSelfCheck: vi.fn(),
    onHint: vi.fn(async () => ({ hint: null, source: null })),
    isActiveTurn: true,
    ...overrides,
  };
}

describe('PracticeCard LaTeX paste and display', () => {
  it('converts pasted LaTeX to Unicode immediately inside the textarea', () => {
    render(<PracticeCard {...makeProps()} />);
    const textarea = screen.getByLabelText('Your answer') as HTMLTextAreaElement;
    const raw =
      'The net electric flux through the closed surface is \\(5.65 \\times 10^5\\text{ N}\\cdot\\text{m}^2/\\text{C}\\) (or \\(\\text{V}\\cdot\\text{m}\\)).';

    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: (type: string) => (type === 'text/plain' ? raw : '') },
    });
    let notCancelled = true;
    act(() => {
      notCancelled = textarea.dispatchEvent(pasteEvent);
    });

    expect(notCancelled).toBe(false);
    expect(textarea.value).toBe(
      'The net electric flux through the closed surface is 5.65 × 10⁵ N·m²/C (or V·m).',
    );
  });

  it('does not call preventDefault when pasting plain text or currency', () => {
    render(<PracticeCard {...makeProps()} />);
    const textarea = screen.getByLabelText('Your answer') as HTMLTextAreaElement;

    for (const plain of ['Chlorophyll absorbs sunlight', '$5 and $10', '(about 20)']) {
      const pasteEvent = new Event('paste', { bubbles: true, cancelable: true });
      Object.defineProperty(pasteEvent, 'clipboardData', {
        value: { getData: (type: string) => (type === 'text/plain' ? plain : '') },
      });
      const notCancelled = textarea.dispatchEvent(pasteEvent);
      expect(notCancelled).toBe(true);
    }
  });

  it('replaces only the selected range when pasting LaTeX in the middle of text', () => {
    render(<PracticeCard {...makeProps()} />);
    const textarea = screen.getByLabelText('Your answer') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'Flux is OLD here.' } });
    textarea.setSelectionRange(8, 11); // "OLD"

    const pasted = '\\(20\\text{ N}\\cdot\\text{m}^2/\\text{C}\\)';
    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: (type: string) => (type === 'text/plain' ? pasted : '') },
    });
    act(() => {
      textarea.dispatchEvent(pasteEvent);
    });

    expect(textarea.value).toBe('Flux is 20 N·m²/C here.');
    const expectedCaret = 'Flux is 20 N·m²/C'.length;
    expect(textarea.selectionStart).toBe(expectedCaret);
    expect(textarea.selectionEnd).toBe(expectedCaret);
  });

  it('renders raw LaTeX cleanly as Unicode in Your answer: after submit', async () => {
    const raw = 'The electric flux through the surface is \\(20\\text{ N}\\cdot\\text{m}^2\\text{ C}^{-1}\\).';
    render(<PracticeCard {...makeProps()} />);
    const textarea = screen.getByLabelText('Your answer') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: raw } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit answer' }));

    const yours = await screen.findByText(/Your answer:/);
    expect(yours.parentElement?.textContent).toBe(
      'Your answer: The electric flux through the surface is 20 N·m² C⁻¹.',
    );
  });

  it('renders reloaded history LaTeX as Unicode and escapes untrusted HTML safely', () => {
    const { container, rerender } = render(
      <PracticeCard
        {...makeProps({
          explanation: {
            reply:
              'The net electric flux through the closed surface is \\(\\approx 5.65 \\times 10^5\\text{ N}\\cdot\\text{m}^2/\\text{C}\\) (or \\(\\text{V}\\cdot\\text{m}\\))',
            text: 'Nice work!',
            streaming: false,
            attemptId: 'att-hist',
          },
        })}
      />,
    );
    expect(container.textContent).toContain(
      'Your answer: The net electric flux through the closed surface is ≈ 5.65 × 10⁵ N·m²/C (or V·m)',
    );

    rerender(
      <PracticeCard
        {...makeProps({
          explanation: {
            reply: '<img src=x onerror=alert(1)>',
            text: 'Checked.',
            streaming: false,
            attemptId: 'att-xss',
          },
        })}
      />,
    );
    expect(container.querySelector('img')).toBeNull();
    expect(container.textContent).toContain('<img src=x onerror=alert(1)>');
  });

  it('ignores paste while the mic is listening and keeps the textarea readOnly', () => {
    mockTranscriber.status = 'listening';
    render(<PracticeCard {...makeProps()} />);
    const textarea = screen.getByLabelText('Your answer') as HTMLTextAreaElement;
    expect(textarea.readOnly).toBe(true);

    const raw = '\\(20\\text{ N}\\cdot\\text{m}^2/\\text{C}\\)';
    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: (type: string) => (type === 'text/plain' ? raw : '') },
    });
    let notCancelled = true;
    act(() => {
      notCancelled = textarea.dispatchEvent(pasteEvent);
    });

    expect(notCancelled).toBe(true);
    expect(textarea.value).toBe('');
  });

  it('converts pasted mixed-number fraction with units to clean Unicode spacing', () => {
    render(<PracticeCard {...makeProps()} />);
    const textarea = screen.getByLabelText('Your answer') as HTMLTextAreaElement;
    const raw = '1\\frac{1}{2}\\text{ hours}';

    const pasteEvent = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: { getData: (type: string) => (type === 'text/plain' ? raw : '') },
    });
    let notCancelled = true;
    act(() => {
      notCancelled = textarea.dispatchEvent(pasteEvent);
    });

    expect(notCancelled).toBe(false);
    expect(textarea.value).toBe('1 1/2 hours');
  });
});
