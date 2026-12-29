import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import AskNext from './AskNext';
import LearnActions from './LearnActions';
import PracticeCard from './PracticeCard';
import WelcomeBack from './WelcomeBack';

const none = () => undefined;

const chips = (props: Partial<Parameters<typeof LearnActions>[0]> = {}) =>
  renderToStaticMarkup(<LearnActions interests={[]} answerCount={0} onAsk={none} {...props} />);

describe('LearnActions', () => {
  it('has no Check me any more, and asks "Got it" only when there is no practice question', () => {
    expect(chips()).not.toContain('Check me');
    expect(chips()).toContain('Got it');
    expect(chips({ hasPractice: true })).not.toContain('Got it');
  });

  it('asks whether the student had it after the tutor explained their practice answer', () => {
    const html = chips({ onSelfCheck: none });
    expect(html).toContain('Did you have it?');
    expect(html).toContain('I had it');
    expect(html).toContain('I missed something');
  });

  it('formats LaTeX to Unicode in Your answer was:', () => {
    const html = chips({
      onSelfCheck: none,
      reply: 'The electric flux through the square is \\(20\\text{ N}\\cdot\\text{m}^2/\\text{C}\\).',
    });
    expect(html).toContain('The electric flux through the square is 20 N·m²/C.');
  });

  it('takes the example from the next interest in turn, or an everyday one', () => {
    expect(chips({ interests: ['cricket', 'video games'], answerCount: 1 })).toContain(
      'Example from video games',
    );
    expect(chips({ answerCount: 1 })).toContain('Show an example');
  });

  it('offline, keeps only "Got it": no example, other way or more for the laptop\'s model', () => {
    const html = chips({ offline: true, interests: ['football'] });
    expect(html).toContain('Got it');
    expect(html).not.toContain('Example from');
    expect(html).not.toContain('Explain another way');
    expect(html).not.toContain('Tell me more');
    expect(chips({ interests: ['football'] })).toContain('Example from football');
  });

});

describe('PracticeCard', () => {
  it('asks the practice question with a place to answer, a hint and a way to skip', () => {
    const html = renderToStaticMarkup(
      <PracticeCard
        question="Which has more inertia, a cat or an elephant?"
        onAnswer={() => Promise.resolve({ right: false, answer: null, attempt_id: null })}
        onExplain={none}
        onSelfCheck={none}
        onHint={() => Promise.resolve({ hint: null, source: null })}
      />,
    );
    expect(html).toContain('Your turn');
    expect(html).toContain('Which has more inertia, a cat or an elephant?');
    expect(html).toContain('Submit answer');
    expect(html).toContain('Hint');
    expect(html).toContain('Skip');
    expect(html.toLowerCase()).not.toContain('wrong');
  });

  it('lets the student say the answer, with a mic beside the box', () => {
    const html = renderToStaticMarkup(
      <PracticeCard
        question="Which particle has no charge, the electron or the neutron?"
        onAnswer={() => Promise.resolve({ right: false, answer: null, attempt_id: null })}
        onExplain={none}
        onSelfCheck={none}
        onHint={() => Promise.resolve({ hint: null, source: null })}
      />,
    );
    expect(html).toContain('aria-label="Say your answer"');
    expect(html).toContain('placeholder="Type or say your answer"');
  });

  it('formats LaTeX to Unicode in Your answer: on reloaded history', () => {
    const html = renderToStaticMarkup(
      <PracticeCard
        question="What is the net electric flux?"
        onAnswer={() => Promise.resolve({ right: false, answer: null, attempt_id: null })}
        onExplain={none}
        onSelfCheck={none}
        onHint={() => Promise.resolve({ hint: null, source: null })}
        explanation={{
          reply:
            'The net electric flux through the closed surface is \\(\\approx 5.65 \\times 10^5\\text{ N}\\cdot\\text{m}^2/\\text{C}\\) (or \\(\\text{V}\\cdot\\text{m}\\))',
          text: 'Nice work!',
          streaming: false,
          attemptId: 'att-1',
        }}
      />,
    );
    expect(html).toContain(
      'The net electric flux through the closed surface is ≈ 5.65 × 10⁵ N·m²/C (or V·m)',
    );
  });
});

describe('WelcomeBack', () => {
  it('greets by name and says what the chat was about and where in the books', () => {
    const html = renderToStaticMarkup(
      <WelcomeBack
        name="Asha"
        topic="What is inertia?"
        place="Science, Chapter 8"
        lastUsed={Date.now() - 3 * 24 * 60 * 60 * 1000}
        onAsk={none}
        onNewChat={none}
      />,
    );
    expect(html).toContain('Welcome back, Asha!');
    expect(html).toContain('3 days ago we talked about “What is inertia?” in Science, Chapter 8.');
    expect(html).toContain('Quick recap');
  });
});

describe('AskNext', () => {
  it('shows the questions to ask next only when the tutor wrote some', () => {
    const html = renderToStaticMarkup(
      <AskNext questions={['What are the types of force?', 'What is friction?']} onAsk={none} />,
    );
    expect(html).toContain('Ask next');
    expect(html).toContain('What are the types of force?');
    expect(html).toContain('What is friction?');
    expect(renderToStaticMarkup(<AskNext questions={[]} onAsk={none} />)).toBe('');
  });
});
