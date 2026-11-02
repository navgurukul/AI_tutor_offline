import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import MarkdownRenderer from './MarkdownRenderer';

describe('MarkdownRenderer component', () => {
  it('renders inline math with KaTeX markup from \\( ... \\)', () => {
    const raw = 'A body has a charge of \\(-3.2\\times10^{-18}\\,C\\).';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    expect(html).toContain('class="katex"');
    expect(html).toContain('10^{-18}');
  });

  it('renders block math equations in display mode from \\[ ... \\]', () => {
    const raw = '\n\n\\[\nF = \\frac{k|q_1 q_2|}{r^2}\n\\]\n\n';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    expect(html).toContain('class="katex-display"');
    expect(html).toContain('class="katex"');
  });

  it('renders dollar delimited math correctly', () => {
    const raw = 'Dividing $-3.2 \\times 10^{-18}$ by $-1.6 \\times 10^{-19}$ gives 20. Charge is ($q_1$) and $F = \\frac{k |q_1 q_2|}{r^2}$.';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    expect(html).toContain('class="katex"');
    expect(html).toContain('10^{-18}');
    expect(html).toContain('10^{-19}');
    expect(html).toContain('q_1');
    expect(html).toContain('mfrac');
  });

  it('renders standard markdown elements like bold terms and text', () => {
    const markdown = '## Coulomb Law\n\nThis is a **key concept**.\n\n- Item 1\n- Item 2';
    const html = renderToStaticMarkup(<MarkdownRenderer content={markdown} />);
    expect(html).toContain('Coulomb');
    expect(html).toContain('Law');
    expect(html).toContain('key');
    expect(html).toContain('concept');
    expect(html).toContain('Item');
    expect(html).toContain('1');
    expect(html).toContain('2');
  });

  it('safely handles malformed math without throwing', () => {
    expect(() => {
      renderToStaticMarkup(<MarkdownRenderer content="Bad math: $\\invalidcommand{foo}$" />);
    }).not.toThrow();
  });

  it('highlights spoken words on text nodes using activeWordIndex while leaving math untouched', () => {
    const raw = 'The formula is $F = ma$ right now.';
    // Text words: "The" (0), "formula" (1), "is" (2), math node bypassed, "right" (3), "now." (4)
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} activeWordIndex={1} />);
    expect(html).toContain('speaking');
    expect(html).toContain('said');
    expect(html).toContain('now');
    expect(html).toContain('bg-purple-200');

    // "formula" is index 1, so it should have the 'now' and 'bg-purple-200' class
    expect(html).toMatch(/<span class="[^"]*now[^"]*bg-purple-200[^"]*">formula\s*<\/span>/);

    // "The" is index 0 (< 1), so it should have the 'said' class
    expect(html).toMatch(/<span class="[^"]*said[^"]*">The\s*<\/span>/);

    // Math node should remain intact with class="katex" and NOT be wrapped in word span
    expect(html).toContain('class="katex"');
    expect(html).not.toMatch(/<span class="[^"]*word[^"]*"><span class="katex">/);
  });

  it('forces inline rendering for inline math chunks without block-level p tags', () => {
    const raw = 'one charge ($q_1$) is $2 \\times 10^{-6}$ C';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    expect(html).toContain('class="katex"');
    // Ensure math chunks do NOT render inside block <p> tags
    expect(html).not.toMatch(/<p[^>]*>.*class="katex".*<\/p>/);
  });
});

