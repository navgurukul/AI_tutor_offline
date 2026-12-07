import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { AboutReplyResult } from '../../api/types';
import { InterestChoices, StyleChoices } from './AboutChoices';
import FirstChat, { firstChatAsks } from './FirstChat';
import { FIRST_QUESTIONS } from './firstQuestions';
import GetToKnowYou from './GetToKnowYou';
import LearnedLine, { learnedText } from './LearnedLine';

const none = () => undefined;
const done = () => Promise.resolve();
const read = () => Promise.resolve({} as AboutReplyResult);

const firstChat = (ask: ('interests' | 'style')[]) =>
  renderToStaticMarkup(
    <FirstChat
      name="Asha"
      ask={ask}
      classNum={8}
      voiceOn={false}
      onRead={read}
      onDone={done}
      onQuestion={done}
    />,
  );

describe('FirstChat', () => {
  it('asks what the student skipped as a plain question, with no options to tap', () => {
    const html = firstChat(['interests', 'style']);
    expect(html).toContain('Hi Asha! Before we start, what do you enjoy doing in your free time?');
    // No hobby chips: the student types or speaks the answer.
    expect(html).not.toContain('Football');
    expect(html).not.toContain('What you enjoy');
    expect(html).toContain('Skip for now');
  });

  it('asks only the style when the hobbies were given', () => {
    const html = firstChat(['style']);
    expect(html).toContain('do you like my answers short and quick, or step by step?');
    expect(html).not.toContain('free time');
  });

  it('never asks a student who skipped the personal questions what they enjoy or how to explain', () => {
    // Skipping means not telling the tutor either (privacy policy, "Your choices"; #32).
    const skipped = {
      interests: [],
      hobbies: [],
      favouriteGames: [],
      moviePreferences: [],
      explainStyle: null,
      privacy: { version: '2026-11-25-draft', choice: 'skipped' as const, answeredAt: 0 },
    };
    expect(firstChatAsks(skipped)).toEqual([]);
    // Not answered yet counts the same.
    expect(firstChatAsks({ ...skipped, privacy: null })).toEqual([]);
    // Having said "I'm in", they are asked both, and only what is missing.
    const agreed = { ...skipped, privacy: { ...skipped.privacy, choice: 'agreed' as const } };
    expect(firstChatAsks(agreed)).toEqual(['interests', 'style']);
    expect(firstChatAsks({ ...agreed, explainStyle: 'short' })).toEqual(['interests']);
    expect(firstChatAsks({ ...agreed, hobbies: ['chess'] })).toEqual(['style']);
  });

  it('has starter questions for every class, from its books', () => {
    for (const questions of Object.values(FIRST_QUESTIONS)) {
      expect(questions.length).toBeGreaterThanOrEqual(2);
      for (const question of questions) expect(question.endsWith('?')).toBe(true);
    }
  });
});

describe('LearnedLine', () => {
  it('says what the tutor will remember, with an undo', () => {
    const items = [
      { kind: 'interest' as const, text: 'football' },
      { kind: 'note' as const, text: 'finds fractions hard' },
    ];
    expect(learnedText(items)).toBe('you like football, finds fractions hard');
    const html = renderToStaticMarkup(<LearnedLine items={items} onUndo={done} />);
    expect(html).toContain('I’ll remember: you like football, finds fractions hard.');
    expect(html).toContain('Undo');
  });
});

describe('About me', () => {
  it('lists what the tutor remembers, each one to forget', () => {
    const html = renderToStaticMarkup(
      <GetToKnowYou
        name="Asha"
        voiceOn={false}
        initial={{ interests: ['cricket'], explainStyle: 'short', notes: ['finds fractions hard'] }}
        onDone={done}
        onCancel={none}
      />,
    );
    expect(html).toContain('finds fractions hard');
    expect(html).toContain('Forget: finds fractions hard');
    expect(html).toContain('Save');
  });

  it('shows no remembered list when there is nothing', () => {
    const html = renderToStaticMarkup(
      <GetToKnowYou
        name="Asha"
        voiceOn={false}
        initial={{ interests: [], explainStyle: null }}
        onDone={done}
        onCancel={none}
      />,
    );
    expect(html).not.toContain('What I remember');
  });

  it('renders all 4 preference categories, pre-fills choices, and shows custom inputs and buttons', () => {
    const html = renderToStaticMarkup(
      <GetToKnowYou
        name="Asha"
        voiceOn={false}
        initial={{
          interests: ['space'],
          hobbies: ['drawing'],
          favouriteGames: ['cricket'],
          moviePreferences: ['sci-fi'],
          explainStyle: 'steps',
        }}
        onDone={done}
        onCancel={none}
      />,
    );
    // Categories
    expect(html).toContain('Interests');
    expect(html).toContain('Hobbies');
    expect(html).toContain('Favourite Games');
    expect(html).toContain('Movie Preferences');

    // Pre-filled active chips
    expect(html).toMatch(/aria-pressed="true"[^>]*>.*Space/);
    expect(html).toMatch(/aria-pressed="true"[^>]*>.*Drawing/);
    expect(html).toMatch(/aria-pressed="true"[^>]*>.*Cricket/);
    expect(html).toMatch(/aria-pressed="true"[^>]*>.*Sci-Fi/);

    // Placeholders
    expect(html).toContain('placeholder="Like astronomy or nature"');
    expect(html).toContain('placeholder="Like origami or singing"');
    expect(html).toContain('placeholder="Like chess or basketball"');
    expect(html).toContain('placeholder="Like adventure or mystery"');

    // How do you like things explained?
    expect(html).toContain('How do you like things explained?');
    expect(html).toMatch(/aria-pressed="true"[^>]*>🪜 Step by step/);

    // Save and Cancel buttons
    expect(html).toContain('Save');
    expect(html).toContain('Cancel');
  });
});

describe('AboutChoices', () => {
  it('marks the hobbies and style picked, and keeps the typed ones', () => {
    const interests = renderToStaticMarkup(
      <InterestChoices picked={['football', 'chess']} onChange={none} />,
    );
    expect(interests).toMatch(/aria-pressed="true"[^>]*>.*Football/);
    expect(interests).toContain('chess');
    const style = renderToStaticMarkup(<StyleChoices value="steps" onPick={none} />);
    expect(style).toMatch(/aria-pressed="true"[^>]*>🪜 Step by step/);
  });
});
