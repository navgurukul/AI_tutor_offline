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
    const raw = 'Dividing $-3.2 \\times 10^{-18}$ by $-1.6 \\times 10^{-19}$ gives 20.';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    expect(html).toContain('class="katex"');
    expect(html).toContain('10^{-18}');
    expect(html).toContain('10^{-19}');
  });

  it('renders standard markdown elements like bold terms, headings, and lists', () => {
    const markdown = '## Coulomb Law\n\nThis is a **key concept**.\n\n- Item 1\n- Item 2';
    const html = renderToStaticMarkup(<MarkdownRenderer content={markdown} />);
    expect(html).toContain('class="h5"');
    expect(html).toContain('Coulomb Law');
    expect(html).toContain('key concept');
    expect(html).toContain('<li>Item 1</li>');
    expect(html).toContain('<li>Item 2</li>');
  });

  it('safely handles malformed math without throwing', () => {
    expect(() => {
      renderToStaticMarkup(<MarkdownRenderer content="Bad math: $\\invalidcommand{foo}$" />);
    }).not.toThrow();
  });
});
