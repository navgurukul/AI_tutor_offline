import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import VoiceControl from './VoiceControl';

const none = () => undefined;

describe('VoiceControl', () => {
  it('labels the speed choice while the voice is on', () => {
    const html = renderToStaticMarkup(
      <VoiceControl voiceOn speed="normal" onVoice={none} onSpeed={none} />,
    );
    expect(html).toContain('Voice On');
    expect(html).toContain('aria-label="Voice speed"');
    expect(html).toContain('>Speed<');
    expect(html).toContain('>Normal<');
    expect(html).toContain('>Slow<');
  });

  it('hides the speed while the voice is off, as it changes nothing then', () => {
    const html = renderToStaticMarkup(
      <VoiceControl voiceOn={false} speed="slow" onVoice={none} onSpeed={none} />,
    );
    expect(html).toContain('Voice Off');
    expect(html).not.toContain('Voice speed');
    expect(html).not.toContain('>Slow<');
  });
});
