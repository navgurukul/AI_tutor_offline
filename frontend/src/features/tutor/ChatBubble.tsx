import { LogoMark } from '@/components/Logo';

import { tutorMessages } from './messages';
import { SourceList } from './SourceList';
import type { Exchange } from './turnMachine';

export function QuestionBubble({ text }: { text: string }) {
  return (
    <p className="bubble bubble-question">
      <span className="visually-hidden">{tutorMessages.youAsked}</span>
      {text}
    </p>
  );
}

export function AnswerBubble({ exchange }: { exchange: Exchange }) {
  const { answer, sources, status } = exchange;
  const note = noteFor(exchange);
  return (
    <article
      className="answer"
      aria-label={tutorMessages.answer}
      aria-busy={status === 'waiting' || status === 'streaming'}
    >
      <LogoMark />
      <div className="bubble bubble-answer">
        {status === 'waiting' && <Thinking />}
        {answer && (
          <p className="answer-text">
            {answer}
            {status === 'streaming' && <span className="caret" aria-hidden="true" />}
          </p>
        )}
        {note && <p className={`answer-note answer-note-${status}`}>{note}</p>}
        {sources && sources.length > 0 && <SourceList sources={sources} />}
      </div>
    </article>
  );
}

function Thinking() {
  return (
    <p className="thinking">
      <span className="dots" aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
      {tutorMessages.thinking}
    </p>
  );
}

function noteFor({ status, sources }: Exchange): string | null {
  switch (status) {
    case 'done':
      // The prompt keeps the model to the textbook, so with no passages it declines (02 §5).
      return sources?.length === 0 ? tutorMessages.notes.notInTextbooks : null;
    case 'stopped':
      return tutorMessages.notes.stopped;
    case 'failed':
      return tutorMessages.notes.failed;
    default:
      return null;
  }
}
