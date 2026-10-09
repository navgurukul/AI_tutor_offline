import { BookIcon, ChatIcon, FollowUpIcon } from '@/components/icons';

import { tutorMessages } from './messages';

export function EmptyState({ book }: { book: string }) {
  const { empty } = tutorMessages;
  return (
    <div className="empty">
      <h2>{empty.title}</h2>
      <p>{empty.intro(book)}</p>
      <ul className="tips">
        <li>
          <ChatIcon /> {empty.tipOwnWords}
        </li>
        <li>
          <FollowUpIcon /> {empty.tipFollowUp}
        </li>
        <li>
          <BookIcon /> {empty.tipPages}
        </li>
      </ul>
    </div>
  );
}
