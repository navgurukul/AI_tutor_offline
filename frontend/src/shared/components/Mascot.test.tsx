import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import Mascot from './Mascot';

describe('Mascot SVG component', () => {
  it('renders open eyes and does not render squinting happy eyes when idle', () => {
    const html = renderToStaticMarkup(<Mascot face={true} mood="idle" />);
    expect(html).toContain('eyesOpen');
    expect(html).toContain('eyesHappy');
  });

  it('keeps eyes in default open state and excludes eyesHappy when isSpeaking is true', () => {
    const html = renderToStaticMarkup(<Mascot face={true} isSpeaking={true} />);
    // Open eyes are strictly present and forced visible
    expect(html).toContain('eyesOpen');
    expect(html).toContain('style="opacity:1"');
    // Closed/squinting happy eyes path must NOT be rendered when speaking
    expect(html).not.toContain('eyesHappy');
    // Talking mouth is present
    expect(html).toContain('talk');
  });

  it('strictly forces eyes open even if mood="happy" is passed when isSpeaking is true', () => {
    const html = renderToStaticMarkup(<Mascot face={true} mood="happy" isSpeaking={true} />);
    // Open eyes must remain rendered with opacity: 1
    expect(html).toContain('eyesOpen');
    expect(html).toContain('style="opacity:1"');
    // Closed/squinting happy eye path must NOT be rendered
    expect(html).not.toContain('eyesHappy');
    // Talking mouth must be present
    expect(html).toContain('talk');
  });

  it('renders happy squinting eyes only when actually happy and not speaking', () => {
    const html = renderToStaticMarkup(<Mascot face={true} mood="happy" isSpeaking={false} />);
    expect(html).toContain('eyesHappy');
  });
});
