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

const TABLE_DIVIDER_RE = /^\s*\|?[\s:-]+\|[\s|:-]*$/;

type ContentBlock =
  | { kind: 'text'; text: string }
  | { kind: 'table'; headers: string[]; rows: string[][] };

// Inline and block math: a "|" inside one ($F = k|q_1 q_2|/r^2$) is part of the formula, not a
// cell border. \(…\) and \[…\] are already $…$ and $$…$$ here (formatLaTeXDelimiters).
// No space just inside the dollars, as Markdown reads inline math: "| Pen | $5 | $6 |" is
// prices in two cells, not one formula across the border.
const MATH_SPAN_RE = /(\$\$[\s\S]*?\$\$|\$(?=\S)[^$\n]*?(?<=\S)\$)/g;

function parseTableRow(line: string): string[] {
  const kept: string[] = [];
  const keep = (text: string) => {
    kept.push(text);
    return `\uE000${kept.length - 1}\uE000`;
  };
  // Math first, then an escaped "\|", which GFM shows as a plain "|" inside the cell.
  const masked = line
    .replace(MATH_SPAN_RE, keep)
    .replace(/\\\|/g, () => keep('|'));
  return masked
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((cell) => cell.replace(/\uE000(\d+)\uE000/g, (_, i: string) => kept[Number(i)] ?? '').trim());
}

function splitTableBlocks(text: string): ContentBlock[] {
  const lines = text.split('\n');
  const blocks: ContentBlock[] = [];
  let textLines: string[] = [];
  let i = 0;

  const flushText = () => {
    if (!textLines.length) return;
    const joined = textLines.join('\n').trim();
    if (joined) blocks.push({ kind: 'text', text: joined });
    textLines = [];
  };

  while (i < lines.length) {
    const line = lines[i] ?? '';
    const nextLine = lines[i + 1] ?? '';
    if (
      line.trim().startsWith('|') &&
      i + 1 < lines.length &&
      nextLine.includes('-') &&
      TABLE_DIVIDER_RE.test(nextLine)
    ) {
      flushText();
      const headers = parseTableRow(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length) {
        const rowLine = lines[i] ?? '';
        if (!rowLine.trim().startsWith('|')) break;
        rows.push(parseTableRow(rowLine));
        i += 1;
      }
      blocks.push({ kind: 'table', headers, rows });
      continue;
    }
    textLines.push(line);
    i += 1;
  }

  flushText();
  return blocks;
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
  const blocks = splitTableBlocks(formattedText);
  let globalWordIndex = 0;

  const renderInlineContent = (segment: string, keyPrefix: string): React.ReactNode => {
    if (!segment) return null;
    // Split raw AI message string using math regex to isolate math blocks from text blocks
    const parts = segment.split(/(\$\$[\s\S]*?\$\$|\$[\s\S]*?\$)/g);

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
          <React.Fragment key={`${keyPrefix}-math-${partIndex}`}>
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
        <span key={`${keyPrefix}-text-${partIndex}`}>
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

                        // A code span or bold run can cover several words (#101 on dev).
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
  };

  return blocks.map((block, blockIndex) => {
    if (block.kind === 'table') {
      return (
        <div key={`table-${blockIndex}`} className={styles.tableWrapper}>
          <table>
            <thead>
              <tr>
                {block.headers.map((header, colIndex) => (
                  <th key={`th-${colIndex}`}>
                    {renderInlineContent(header, `th-${blockIndex}-${colIndex}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={`tr-${rowIndex}`}>
                  {block.headers.map((_, colIndex) => (
                    <td key={`td-${rowIndex}-${colIndex}`}>
                      {renderInlineContent(row[colIndex] ?? '', `td-${blockIndex}-${rowIndex}-${colIndex}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }

    return (
      <React.Fragment key={`block-${blockIndex}`}>
        {renderInlineContent(block.text, `b-${blockIndex}`)}
      </React.Fragment>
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
