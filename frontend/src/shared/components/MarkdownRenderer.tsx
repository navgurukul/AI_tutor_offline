import 'katex/dist/katex.min.css';
import React, { useMemo } from 'react';
import ReactMarkdown from 'react-markdown';
import rehypeKatex from 'rehype-katex';
import remarkMath from 'remark-math';
import { formatLaTeXDelimiters } from '../utils/formatLaTeX';
import styles from './MarkdownRenderer.module.css';

interface MarkdownRendererProps {
  content: string;
  className?: string;
  activeWordIndex?: number;
  spokenWord?: number;
}

/**
 * Custom chunking renderer:
 * Pre-processes the string to separate math blocks from regular text blocks before rendering,
 * so the TTS engine's activeWordIndex tracks word-by-word accurately while KaTeX math formulas
 * render perfectly without interference.
 */
export function renderChunkedMessage(
  text: string,
  activeWordIndex?: number,
): React.ReactNode {
  if (!text) return null;

  // Format any \( ... \) and \[ ... \] delimiters into $ and $$
  const formattedText = formatLaTeXDelimiters(text);

  // Split raw AI message string using math regex to isolate math blocks from text blocks
  const parts = formattedText.split(/(\$\$[\s\S]*?\$\$|\$[\s\S]*?\$)/g);
  let globalWordIndex = 0;

  return parts.map((part, partIndex) => {
    if (!part) return null;

    // If the part is Math (starts with $): Render it directly using lightweight ReactMarkdown (do not increment word index)
    if (part.startsWith('$')) {
      const isBlock = part.startsWith('$$');
      const followingText = parts[partIndex + 1] ?? '';
      const hasSpaceAfterInlineMath = !isBlock && /^[\t ]/.test(followingText);
      const currentIndex = globalWordIndex++;
      const isCurrent = activeWordIndex !== undefined && currentIndex === activeWordIndex;
      const isPast = activeWordIndex !== undefined && currentIndex < activeWordIndex;
      let cls = `${styles.word} word ${isBlock ? styles.blockMath : styles.inlineMath}`;
      if (isCurrent) cls += ` ${styles.now} now bg-purple-200`;
      else if (isPast) cls += ` ${styles.said} said`;
      const mathSource = isBlock ? `\n\n$$\n${part.slice(2, -2)}\n$$\n\n` : part;
      return (
        <React.Fragment key={`math-${partIndex}`}>
          <span
            className={cls}
            data-word-index={currentIndex}
          >
            <ReactMarkdown
              remarkPlugins={[remarkMath]}
              rehypePlugins={[[rehypeKatex, { throwOnError: false, errorColor: '#cc0000', strict: false }]]}
              components={{
                p: 'span',
              }}
            >
              {mathSource}
            </ReactMarkdown>
          </span>
          {hasSpaceAfterInlineMath ? ' ' : null}
        </React.Fragment>
      );
    }

    // If the part is Regular Text:
    // Split by paragraphs to preserve layout and paragraph breaks
    const paragraphs = part.split(/\n{2,}/);

    return (
      <span key={`text-${partIndex}`}>
        {paragraphs.map((paragraph, paraIndex) => {
          const lines = paragraph.split('\n');

          return (
            <React.Fragment key={`para-${paraIndex}`}>
              {paraIndex > 0 && <span className={styles.paragraphBreak} />}
              {lines.map((line, lineIndex) => {
                const words = line.split(/\s+/).filter(Boolean);
                let inlineCode = false;
                let inlineBold = false;

                return (
                  <React.Fragment key={`line-${lineIndex}`}>
                    {lineIndex > 0 && <br />}
                    {words.map((word, wordIndex) => {
                      // Markdown markers like ## or - are not spoken words
                      const isMarker = /^(#{1,6}|-)$/.test(word);

                      let currentIndex: number | undefined;
                      let isCurrent = false;
                      let isPast = false;

                      if (!isMarker) {
                        currentIndex = globalWordIndex++;
                        isCurrent = activeWordIndex !== undefined && currentIndex === activeWordIndex;
                        isPast = activeWordIndex !== undefined && currentIndex < activeWordIndex;
                      }

                      let cls = `${styles.word} word`;
                      if (isCurrent) cls += ` ${styles.now} now bg-purple-200`;
                      else if (isPast) cls += ` ${styles.said} said`;

                      const wordContent = word.split(/(`|\*\*)/g).map((piece, pieceIndex) => {
                        if (piece === '`') {
                          inlineCode = !inlineCode;
                          return null;
                        }
                        if (piece === '**' && !inlineCode) {
                          inlineBold = !inlineBold;
                          return null;
                        }
                        if (inlineCode) return <code key={pieceIndex}>{piece}</code>;
                        if (inlineBold) return <strong key={pieceIndex}>{piece}</strong>;
                        return piece;
                      });

                      return (
                        <span
                          key={currentIndex !== undefined ? currentIndex : `m-${wordIndex}`}
                          className={cls}
                          data-word-index={currentIndex}
                        >
                          {wordContent}{' '}
                        </span>
                      );
                    })}
                  </React.Fragment>
                );
              })}
            </React.Fragment>
          );
        })}
      </span>
    );
  });
}

export default function MarkdownRenderer({
  content,
  className,
  activeWordIndex,
  spokenWord,
}: MarkdownRendererProps) {
  const currentWordIndex = activeWordIndex ?? spokenWord;
  const isSpeaking = currentWordIndex !== undefined && currentWordIndex >= 0;

  const rendered = useMemo(
    () => renderChunkedMessage(content, currentWordIndex),
    [content, currentWordIndex],
  );

  return (
    <div
      className={[
        styles.markdown,
        isSpeaking && styles.speaking,
        isSpeaking && 'speaking',
        className,
      ]
        .filter(Boolean)
        .join(' ')}
    >
      {rendered}
    </div>
  );
}
