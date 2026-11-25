import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { Problem } from '../../../api/types';
import type { ChatMessage } from '../chatTypes';
import { MessageList } from './MessageList';

const messages: ChatMessage[] = [
  { id: 'question-1', role: 'student', text: 'Explain Newton’s first law.', at: 1 },
];

const responseError: Problem = {
  type: 'urn:ai-tutor:error:unreachable',
  title: "Can't reach the tutor",
  status: 0,
  code: 'UNREACHABLE',
  detail: "The tutor isn't responding.",
};

function renderMessageList(error: Problem | null, speechNotice: string | null): string {
  return renderToStaticMarkup(
    <MessageList
      messages={messages}
      thinking={null}
      error={error}
      speechNotice={speechNotice}
      speakingId={null}
      spokenWord={-1}
    />,
  );
}

describe('MessageList status notices', () => {
  it('renders TTS failure feedback as a warning status, not an error alert', () => {
    const html = renderMessageList(null, 'The written answer is unchanged. Try Hear Again to replay it.');

    expect(html).toContain('role="status"');
    expect(html).not.toContain('role="alert"');
    expect(html).toContain('The written answer is unchanged. Try Hear Again to replay it.');
  });

  it('keeps tutor/API failures as errors alongside separate speech feedback', () => {
    const html = renderMessageList(responseError, 'Speech could not be completed.');

    expect(html).toContain('role="alert"');
    expect(html).toContain("The tutor isn&#x27;t responding.");
    expect(html).toContain('role="status"');
    expect(html).toContain('Speech could not be completed.');
  });
});
