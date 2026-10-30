import 'katex/dist/katex.min.css';
import React, { useMemo } from 'react';
import ReactMarkdown from 'react-markdown';
import rehypeKatex from 'rehype-katex';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import { formatLaTeXDelimiters } from '../utils/formatLaTeX';
import styles from './MarkdownRenderer.module.css';

interface MarkdownRendererProps {
  content: string;
  className?: string;
  spokenWord?: number;
}

function wrapWords(
  nodes: React.ReactNode,
  spokenWord?: number,
  counter: { index: number } = { index: 0 },
): React.ReactNode {
  if (!nodes || spokenWord === undefined || spokenWord < 0) return nodes;

  return React.Children.map(nodes, (child) => {
    if (typeof child === 'string') {
      const parts = child.split(/(\s+)/);
      return parts.map((part, i) => {
        if (!part) return null;
        if (/^\s+$/.test(part)) return part;
        const wordIdx = counter.index++;
        let cls = `${styles.word} word`;
        if (wordIdx === spokenWord) cls += ` ${styles.now} now`;
        else if (wordIdx < spokenWord) cls += ` ${styles.said} said`;
        return (
          <span key={i} className={cls}>
            {part}
          </span>
        );
      });
    }

    if (React.isValidElement(child)) {
      const className = (child.props as { className?: string })?.className || '';
      if (className.includes('katex')) {
        const wordIdx = counter.index++;
        let cls = `${styles.word} ${styles.mathWord} word`;
        if (wordIdx === spokenWord) cls += ` ${styles.now} now`;
        else if (wordIdx < spokenWord) cls += ` ${styles.said} said`;
        return <span className={cls}>{child}</span>;
      }
      const children = (child.props as { children?: React.ReactNode })?.children;
      if (children) {
        return React.cloneElement(child, {
          children: wrapWords(children, spokenWord, counter),
        } as React.Attributes & { children: React.ReactNode });
      }
    }

    return child;
  });
}

export default function MarkdownRenderer({
  content,
  className,
  spokenWord,
}: MarkdownRendererProps) {
  // Format raw LaTeX delimiters \(, \), \[, \] into $, $$
  const formattedContent = useMemo(() => formatLaTeXDelimiters(content), [content]);
  const counterRef = React.useRef({ index: 0 });
  counterRef.current.index = 0;

  const components = useMemo(() => {
    const isSpeakingTracking = spokenWord !== undefined && spokenWord >= 0;

    return {
      h1: ({ children }: { children?: React.ReactNode }) => (
        <h2 className="h4">{isSpeakingTracking ? wrapWords(children, spokenWord, counterRef.current) : children}</h2>
      ),
      h2: ({ children }: { children?: React.ReactNode }) => (
        <h3 className="h5">{isSpeakingTracking ? wrapWords(children, spokenWord, counterRef.current) : children}</h3>
      ),
      h3: ({ children }: { children?: React.ReactNode }) => (
        <h4 className="h6">{isSpeakingTracking ? wrapWords(children, spokenWord, counterRef.current) : children}</h4>
      ),
      strong: ({ children }: { children?: React.ReactNode }) => (
        <strong className={styles.term}>{children}</strong>
      ),
      ul: ({ children }: { children?: React.ReactNode }) => (
        <ul className={styles.list}>{children}</ul>
      ),
      ol: ({ children }: { children?: React.ReactNode }) => (
        <ol className={styles.orderedList}>{children}</ol>
      ),
      li: ({ children }: { children?: React.ReactNode }) => (
        <li>{isSpeakingTracking ? wrapWords(children, spokenWord, counterRef.current) : children}</li>
      ),
      p: ({ children }: { children?: React.ReactNode }) => (
        <p>{isSpeakingTracking ? wrapWords(children, spokenWord, counterRef.current) : children}</p>
      ),
      code: ({ className: codeClassName, children }: { className?: string; children?: React.ReactNode }) => {
        const isBlock = codeClassName && codeClassName.includes('language-');
        if (isBlock) {
          return (
            <pre className={styles.codeBlock}>
              <code className={codeClassName}>{children}</code>
            </pre>
          );
        }
        return <code className={styles.inlineCode}>{children}</code>;
      },
    };
  }, [spokenWord]);

  const isSpeakingTracking = spokenWord !== undefined && spokenWord >= 0;

  return (
    <div
      className={[
        styles.markdown,
        isSpeakingTracking && styles.speaking,
        isSpeakingTracking && 'speaking',
        className,
      ]
        .filter(Boolean)
        .join(' ')}
    >
      <ReactMarkdown
        remarkPlugins={[remarkMath, remarkGfm]}
        rehypePlugins={[[rehypeKatex, { throwOnError: false, errorColor: '#cc0000', strict: false }]]}
        components={components}
      >
        {formattedContent}
      </ReactMarkdown>
    </div>
  );
}
