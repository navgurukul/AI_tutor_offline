import type { Source } from '../../api/types';
import { BookIcon } from '../../components/icons';

export function SourceList({ sources }: { sources: Source[] }) {
  return (
    <div className="sources">
      <p className="sources-title">From your textbook</p>
      <ul>
        {sources.map((source) => (
          <li key={`${source.book_id}:${source.page_start}:${source.heading}`} className="source">
            <BookIcon />
            <div>
              <p className="source-book">
                {source.title} <span className="source-pages">{pages(source)}</span>
                {source.library === 'student' && <span className="source-tag">Your book</span>}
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

function pages({ page_start, page_end }: Source): string {
  return page_start === page_end ? `p. ${page_start}` : `pp. ${page_start}–${page_end}`;
}
