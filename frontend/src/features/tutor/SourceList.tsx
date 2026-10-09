import type { Source } from '@/api/types';
import { BookIcon } from '@/components/icons';

import { tutorMessages } from './messages';

export function SourceList({ sources }: { sources: Source[] }) {
  return (
    <div className="sources">
      <p className="sources-title">{tutorMessages.sources.title}</p>
      <ul>
        {sources.map((source) => (
          <li key={`${source.book_id}:${source.page_start}:${source.heading}`} className="source">
            <BookIcon />
            <div>
              <p className="source-book">
                {source.title} <span className="source-pages">
                  {tutorMessages.sources.pages(source.page_start, source.page_end)}
                </span>
                {source.library === 'student' && <span className="source-tag">{tutorMessages.sources.studentBook}</span>}
              </p>
              <p className="source-place">
                {[source.chapter, source.heading].filter(Boolean).join(' › ')}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
