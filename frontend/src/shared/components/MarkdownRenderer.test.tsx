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

  it('keeps single-line display delimiters in display mode after math chunking', () => {
    const raw = 'Newton says:\n\\[\\text{Net Force} = 0 \\implies \\text{Velocity is constant}\\]';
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

  it('renders numeric-first unknown units as math and resumes across consecutive formulas', () => {
    const formulas = ['$60 rpm$', '$5 mA$', '$5 kHz$', '$2 rad/s$', '$2 mv$', '$3 xy$'];
    const raw = `${formulas.join(', ')}; then $E = mc^2$ and $F = ma$.`;
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);

    expect(html.match(/class="katex"/g)?.length).toBe(8);
    expect(html).not.toContain('katex-error');
    expect(html).not.toContain('dollars');
  });

  it('renders currency as prose before separate consecutive formulas', () => {
    const raw = 'It costs $5, and $10 more. Then $E = mc^2$ and $F = ma$.';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    const visible = html.replace(/<[^>]*>/g, '');

    expect(visible).toContain('It costs 5 dollars, and 10 dollars more.');
    expect(html.match(/class="katex"/g)?.length).toBe(2);
    expect(html).not.toContain('katex-error');
  });

  it('renders issue 122 numeric equations as math rather than currency', () => {
    const formulas = [
      '$0 = mgh - \\frac{1}{2}mv^2$',
      '$180^\\circ = \\angle ABC + \\angle BCD + \\angle CAB$',
      '$0 = KE + PE$',
      '$100 = mgh$',
      '$0 = u + at$',
      '$1 + 2ab + a^2b^2$',
    ];
    const html = renderToStaticMarkup(<MarkdownRenderer content={formulas.join(' and ')} />);

    expect(html.match(/class="katex"/g)?.length).toBe(formulas.length);
    expect(html).not.toContain('katex-error');
    expect(html).not.toContain('dollars');
  });

  it('renders formulas after book prices and price ranges', () => {
    const raw =
      'Original Price: $40\nNew Price ($N$). Original Price: $50\nNew Price ($M$). ' +
      'Range $5-$10; the formula is $v^2$.';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    const visible = html.replace(/<[^>]*>/g, '');

    expect(visible).toContain('Original Price: 40 dollars');
    expect(visible).toContain('New Price');
    expect(visible).toContain('Range 5 dollars-10 dollars; the formula is');
    expect(html.match(/class="katex"/g)?.length).toBe(3);
    expect(html).not.toContain('katex-error');
    expect(html).not.toContain('$');
  });

  it('converts contextual angle rings in inline code and rendered math only', () => {
    const content = 'Code: `α+β+γ=180∘`. Math: $α+β+γ=180∘$. Composition: $f∘g$.';
    const html = renderToStaticMarkup(<MarkdownRenderer content={content} />);

    expect(html).toContain('180°');
    expect(html).not.toContain('180∘');
    expect(html).toContain('class="katex"');
    expect(html).toContain('f∘g');
  });

  it('renders braced and unbraced LaTeX degree markers without KaTeX errors', () => {
    const html = renderToStaticMarkup(
      <MarkdownRenderer content={'$180^\\circ$, $180^{\\circ}$, and $180\\degree$'} />,
    );

    expect(html.match(/class="katex"/g)?.length).toBe(3);
    expect(html).not.toContain('katex-error');
  });

  it.each([
    ['\\(\\alpha\\) stands', 'stands'],
    ['$\\beta = 4$ and', 'and'],
    ['\\(\\alpha + \\beta\\) if', 'if'],
    ['\\(\\gamma\\) 4', '4'],
  ])('preserves the source space after inline math before %s', (raw, followingText) => {
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);

    expect(html).toContain('class="katex"');
    expect(html).toMatch(new RegExp(`</span> <span><span[^>]*>${followingText}`));
  });

  it('keeps punctuation attached to Greek math and preserves the following prose space', () => {
    const html = renderToStaticMarkup(<MarkdownRenderer content="\\(\\alpha\\), next" />);

    expect(html).toContain('class="katex"');
    expect(html).toMatch(/<\/span><span><span[^>]*>, <\/span><span[^>]*>next /);
  });

  it('does not add spaces inside a Greek formula or at an unspaced math boundary', () => {
    const html = renderToStaticMarkup(<MarkdownRenderer content="\\(\\alpha+\\beta\\)if" />);

    expect(html).toContain('class="katex"');
    expect(html).not.toMatch(/<\/span> <span><span[^>]*>if/);
  });

  it('renders requested inline and display formulas without disturbing Markdown', () => {
    const raw = [
      'Average Speed',
      '',
      'The **speed** formula is \\(v = \\frac{d}{t}\\).',
      '',
      '\\[',
      'v = \\frac{100}{10} = 10\\text{ m/s}',
      '\\]',
      '',
      'Newton: \\[\\sum F = 0 \\implies v = \\text{constant}\\].',
      'Fractions: \\(\\frac{3}{4} - \\frac{1}{2} = \\frac{1}{4}\\); powers: \\(x_1^2\\).',
    ].join('\n');
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);

    expect(html).toContain('Average ');
    expect(html).toContain('Speed ');
    expect(html).toContain('<strong>speed</strong>');
    expect(html).toContain('class="katex-display"');
    expect(html.match(/class="mfrac"/g)?.length).toBeGreaterThanOrEqual(4);
    expect(html).toContain('class="msupsub"');
    expect(html).toContain('mspace');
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

  it('keeps currency amounts in answer prose out of LaTeX math rendering', () => {
    const raw =
      'You have **$7.50** left. To find this, subtract the amount spent from what you started with: ' +
      '`$20` minus `$12.50` equals `$7.50`. You can think of it like this...';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    const visible = html.replace(/<[^>]*>/g, '');

    expect(visible).toContain('You have 7 dollars and 50 cents left.');
    expect(visible).toContain('20 dollars minus 12 dollars and 50 cents equals 7 dollars and 50 cents.');
    expect(html).toContain('<strong>7</strong>');
    expect(html).toContain('<code>20</code>');
    expect(html).not.toContain('class="katex"');
    expect(html).not.toContain('$');
    expect(html).not.toContain('**');
    expect(html).not.toContain('`');
  });

  it('keeps numeric-first math formulas intact and resumes normal prose after them', () => {
    const raw =
      'The circumference is $2\\pi r$, the exponent is $10^{-7}$, and the resistance is $100 \\Omega$. ' +
      'The rest of the explanation remains readable.';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    const visible = html.replace(/<[^>]*>/g, '');

    expect(html.match(/class="katex"/g)?.length).toBe(3);
    expect(visible).toContain('The circumference is');
    expect(visible).toContain('the exponent is');
    expect(visible).toContain('and the resistance is');
    expect(visible).toContain('The rest of the explanation remains readable.');
    expect(html).not.toContain('dollars');
  });

  it('safely handles malformed math without throwing', () => {
    expect(() => {
      renderToStaticMarkup(<MarkdownRenderer content="Bad math: $\\invalidcommand{foo}$" />);
    }).not.toThrow();
  });

  it('highlights visible prose and math with a single word sequence', () => {
    const raw = 'The formula is $F = ma$ right now.';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} activeWordIndex={3} />);
    expect(html).toContain('speaking');
    expect(html).toContain('said');
    expect(html).toContain('now');
    expect(html).toContain('bg-purple-200');

    expect(html).toMatch(/<span class="[^"]*said[^"]*"[^>]*data-word-index="0"[^>]*>The\s*<\/span>/);
    expect(html).toContain('class="katex"');
    expect(html).toMatch(/class="[^"]*now[^"]*bg-purple-200[^"]*"[^>]*data-word-index="3"/);
  });

  it('forces inline rendering for inline math chunks without block-level p tags', () => {
    const raw = 'one charge ($q_1$) is $2 \\times 10^{-6}$ C';
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    expect(html).toContain('class="katex"');
    // Ensure math chunks do NOT render inside block <p> tags
    expect(html).not.toMatch(/<p[^>]*>.*class="katex".*<\/p>/);
  });

  it.each([
    ['F_c = m * omega^2 * r', 'F_c'],
    ['F_c = mv^2 / r', 'F_c'],
    ['Fc written as plain text', 'Fc'],
    ['F_{c}', 'F_{c}'],
  ])('renders the Fc variable form without treating c as multiplication: %s', (raw, visible) => {
    const html = renderToStaticMarkup(<MarkdownRenderer content={raw} />);
    expect(html).toContain(visible.replace(/[{}_]/g, (character) =>
      character === '_' ? '_' : character === '{' ? '' : '',
    ));
    if (raw.startsWith('F_')) {
      expect(html).toContain('class="katex"');
      expect(html).not.toContain('F<span');
    }
  });

  it('renders Markdown comparison tables inside tableWrapper with KaTeX cells and word tracking', () => {
    const markdown = [
      'Here is the difference:',
      '',
      '| Property | Proton | Neutron |',
      '|---|---|---|',
      '| Symbol | $p^+$ | $n^0$ |',
      '| Charge | +1 (positive) | 0 (neutral) |',
      '',
      'Which is neutral?',
    ].join('\n');

    const html = renderToStaticMarkup(<MarkdownRenderer content={markdown} activeWordIndex={15} />);

    expect(html).toContain('tableWrapper');
    expect(html).toContain('<table><thead><tr>');
    expect(html).toMatch(/<th>.*Property.*<\/th>/);
    expect(html).toMatch(/<th>.*Proton.*<\/th>/);
    expect(html).toMatch(/<th>.*Neutron.*<\/th>/);
    expect(html).toMatch(/<td>.*Symbol.*<\/td>/);
    expect(html).toContain('class="katex"');
    expect(html).not.toContain('|---|---|---|');
    expect(html).toMatch(/class="[^"]*now[^"]*bg-purple-200[^"]*"[^>]*data-word-index="15"[^>]*>Which\s*<\/span>/);
  });

  it('keeps a formula with | inside a table cell whole', () => {
    // Review of #55: "| Force | $F = k|q_1 q_2|/r^2$ |" showed only "$F = k".
    const markdown = [
      '| Quantity | Formula |',
      '|---|---|',
      '| Force | $F = k|q_1 q_2|/r^2$ |',
      '| Field | \\(E = |F|/q\\) |',
    ].join('\n');

    const html = renderToStaticMarkup(<MarkdownRenderer content={markdown} />);

    expect(html).toContain('<annotation encoding="application/x-tex">F = k|q_1 q_2|/r^2</annotation>');
    expect(html).toContain('<annotation encoding="application/x-tex">E = |F|/q</annotation>');
    expect(html.match(/<td>/g)).toHaveLength(4);
  });

  it('keeps prices in separate cells: "$5 | $6" is not one formula', () => {
    const markdown = ['| Item | Price | Offer |', '|---|---|---|', '| Pen | $5 | $6 |'].join('\n');

    const html = renderToStaticMarkup(<MarkdownRenderer content={markdown} />);

    expect(html.match(/<td>/g)).toHaveLength(3);
    expect(html).not.toContain('class="katex"');
  });

  it('reads an escaped \\| as a character in the cell, not a new cell', () => {
    const markdown = ['| Symbol | Meaning |', '|---|---|', '| a \\| b | a or b |'].join('\n');

    const html = renderToStaticMarkup(<MarkdownRenderer content={markdown} />);

    expect(html.match(/<td>/g)).toHaveLength(2);
    expect(html).toMatch(/data-word-index="3">\| <\/span>/);
    expect(html).not.toContain('\\|');
  });

  it('renders orbital shape classification tables cleanly', () => {
    const markdown = [
      'Orbitals are classified by shape.',
      '',
      '| Orbital | Shape | Description |',
      '|---|---|---|',
      '| s-orbital | Spherical | Symmetrical around the nucleus |',
      '| p-orbital | Dumbbell-shaped | Two lobes on opposite sides |',
      '| d-orbital | Double dumbbell | Mostly four lobes |',
      '| f-orbital | Complex | Multi-lobed shapes |',
    ].join('\n');

    const html = renderToStaticMarkup(<MarkdownRenderer content={markdown} />);

    expect(html).toContain('tableWrapper');
    expect(html).toContain('<table><thead><tr>');
    expect(html).toContain('s-orbital');
    expect(html).toContain('Dumbbell-shaped');
    expect(html).toContain('Multi-lobed');
  });
});
