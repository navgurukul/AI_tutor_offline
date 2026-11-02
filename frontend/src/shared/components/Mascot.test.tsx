import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import Mascot from './Mascot';

describe('Mascot component', () => {
  it('renders open eyes and default smile when idle', () => {
    const html = renderToStaticMarkup(<Mascot isSpeaking={false} mood="idle" />);
    expect(html).toContain('eyesOpen');
    expect(html).toContain('smile');
  });

  it('renders happy squinting eyes when mood is happy and not speaking', () => {
    const html = renderToStaticMarkup(<Mascot isSpeaking={false} mood="happy" />);
    expect(html).toContain('eyesHappy');
  });

  it('strictly forces open eyes and omits squinting eyes when isSpeaking is true', () => {
    const html = renderToStaticMarkup(<Mascot isSpeaking={true} mood="idle" />);
    expect(html).toContain('eyesOpen');
    expect(html).not.toContain('eyesHappy');
    expect(html).toContain('speaking');
    expect(html).toContain('talk');
  });

  it('strictly forces open eyes even if mood="happy" when isSpeaking is true', () => {
    const html = renderToStaticMarkup(<Mascot isSpeaking={true} mood="happy" />);
    expect(html).toContain('eyesOpen');
    expect(html).not.toContain('eyesHappy');
    expect(html).toContain('opacity:1');
    expect(html).toContain('speaking');
  });

  it('strictly forces open eyes when speaking prop or speaking pose is passed', () => {
    const htmlWithSpeaking = renderToStaticMarkup(<Mascot speaking={true} />);
    expect(htmlWithSpeaking).toContain('eyesOpen');
    expect(htmlWithSpeaking).not.toContain('eyesHappy');

    const htmlWithPose = renderToStaticMarkup(<Mascot pose="speaking" />);
    expect(htmlWithPose).toContain('eyesOpen');
    expect(htmlWithPose).not.toContain('eyesHappy');
  });
});
