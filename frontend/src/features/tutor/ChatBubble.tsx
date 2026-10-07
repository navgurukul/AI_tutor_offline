import { LogoMark } from '../../components/Logo';
import { SourceList } from './SourceList';
import type { Exchange } from './turnMachine';

export function QuestionBubble({ text }: { text: string }) {
  return (
    <p className="bubble bubble-question">
      <span className="visually-hidden">You asked: </span>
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
      aria-label="Answer"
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
      Thinking…
    </p>
  );
}

function noteFor({ status, sources }: Exchange): string | null {
  switch (status) {
    case 'done':
      // The prompt keeps the model to the textbook, so with no passages it declines (02 §5).
      return sources?.length === 0 ? "I couldn't find this in your textbooks." : null;
    case 'stopped':
      return 'You stopped this answer.';
    case 'failed':
      return "This answer couldn't be finished.";
    default:
      return null;
  }
}
