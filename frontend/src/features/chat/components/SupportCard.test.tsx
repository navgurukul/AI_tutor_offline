import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { SupportCard as Card } from '../../../api/types';
import SupportCard from './SupportCard';
import TutorAnswer from './TutorAnswer';

const CARD: Card = {
  language: 'en',
  title: "You don't have to face this alone",
  message: 'Please talk to someone who can help. These calls are free.',
  helplines: [
    { name: 'Tele-MANAS', number: '14416', what: 'Talk to a counsellor, any time, in your language' },
    { name: 'Childline', number: '1098', what: 'If you are unsafe or need help' },
    { name: 'Emergency', number: '112', what: 'If you are in danger right now' },
  ],
  trusted_adult: 'You can also talk to a parent, a teacher or another adult you trust.',
  spoken: 'Tele-MANAS: one four four one six.',
};

describe('SupportCard', () => {
  it('shows every helpline with its number, and no call links', () => {
    const html = renderToStaticMarkup(<SupportCard card={CARD} onReadAgain={() => undefined} />);
    for (const line of CARD.helplines) {
      expect(html).toContain(`>${line.number}<`);
      expect(html).toContain(line.name);
    }
    expect(html).not.toContain('tel:');
    expect(html).toContain('Keep talking');
    expect(html).toContain('Read the numbers again');
    expect(html).toContain('trust.');
  });

  it('has no read-again button while the voice is off', () => {
    const html = renderToStaticMarkup(<SupportCard card={CARD} />);
    expect(html).not.toContain('Read the numbers again');
  });

  it('labels its buttons in Hindi on a Hindi card', () => {
    const html = renderToStaticMarkup(
      <SupportCard card={{ ...CARD, language: 'hi', title: 'आप अकेले नहीं हैं' }} onReadAgain={() => undefined} />,
    );
    expect(html).toContain('lang="hi"');
    expect(html).toContain('बात जारी रखें');
    expect(html).toContain('नंबर फिर से सुनें');
  });
});

describe('TutorAnswer after a guardrail', () => {
  it('hides provisional text from screen readers while keeping verified text available', () => {
    const html = renderToStaticMarkup(<TutorAnswer text="Inertia" provisional=" is the tendency" />);
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain('>tendency </span>');
    expect(html).toContain('class="visually-hidden">Inertia</span>');
  });

  it('tells a screen reader that a withdrawn answer was replaced', () => {
    const html = renderToStaticMarkup(<TutorAnswer text="I've taken that answer back." withdrawn />);
    expect(html).toContain('role="status"');
    expect(html).toContain('The answer was replaced.');
  });

  it('shows the personal details note above the answer', () => {
    const html = renderToStaticMarkup(
      <TutorAnswer text="Inertia is..." note="No need to share personal details like your phone number or name." />,
    );
    expect(html).toContain('No need to share personal details');
    expect(html.indexOf('No need to share')).toBeLessThan(html.indexOf('Inertia'));
  });

  it('has neither on an ordinary answer', () => {
    const html = renderToStaticMarkup(<TutorAnswer text="Inertia is..." />);
    expect(html).not.toContain('role="status"');
    expect(html).not.toContain('personal details');
  });
});
