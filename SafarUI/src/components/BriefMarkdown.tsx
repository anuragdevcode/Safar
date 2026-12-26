import type { ReactNode } from 'react';

export type BriefInlineToken =
  | { kind: 'text'; value: string }
  | { kind: 'bold'; value: string }
  | { kind: 'italic'; value: string }
  | { kind: 'code'; value: string };

export interface BriefListItem {
  text: string;
  depth: 0 | 1;
}

export type BriefMarkdownBlock =
  | { kind: 'heading'; level: 1 | 2 | 3 | 4; text: string }
  | { kind: 'ul'; items: BriefListItem[] }
  | { kind: 'ol'; items: BriefListItem[] }
  | { kind: 'hr' }
  | { kind: 'paragraph'; lines: string[] };

const INLINE_TOKEN_RE = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*)/g;
const HEADING_RE = /^(#{1,4})\s+(.+)$/;
const UL_ITEM_RE = /^(\s*)[-*]\s+(.+)$/;
const OL_ITEM_RE = /^(\s*)\d+\.\s+(.+)$/;
const HR_RE = /^(?:---+|\*\*\*+)$/;

/** Parse inline bold (`**`), italic (`*`), and code (`` ` ``) spans without HTML interpretation. */
export function parseInlineMarkdown(input: string): BriefInlineToken[] {
  const tokens: BriefInlineToken[] = [];
  let cursor = 0;
  INLINE_TOKEN_RE.lastIndex = 0;

  let match: RegExpExecArray | null;
  while ((match = INLINE_TOKEN_RE.exec(input)) !== null) {
    if (match.index > cursor) {
      tokens.push({ kind: 'text', value: input.slice(cursor, match.index) });
    }
    const raw = match[0];
    if (raw.startsWith('`') && raw.endsWith('`') && raw.length >= 2) {
      tokens.push({ kind: 'code', value: raw.slice(1, -1) });
    } else if (raw.startsWith('**') && raw.endsWith('**') && raw.length >= 4) {
      tokens.push({ kind: 'bold', value: raw.slice(2, -2) });
    } else if (raw.startsWith('*') && raw.endsWith('*') && raw.length >= 2) {
      tokens.push({ kind: 'italic', value: raw.slice(1, -1) });
    } else {
      tokens.push({ kind: 'text', value: raw });
    }
    cursor = match.index + raw.length;
  }

  if (cursor < input.length) {
    tokens.push({ kind: 'text', value: input.slice(cursor) });
  }
  return tokens;
}

/** Parse a concise Markdown brief into structured blocks safe for React JSX rendering. */
export function parseBriefMarkdown(markdown: string): BriefMarkdownBlock[] {
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n');
  const blocks: BriefMarkdownBlock[] = [];
  let paragraphLines: string[] = [];
  let ulItems: BriefListItem[] = [];
  let olItems: BriefListItem[] = [];

  const flushParagraph = () => {
    if (paragraphLines.length > 0) {
      blocks.push({ kind: 'paragraph', lines: paragraphLines });
      paragraphLines = [];
    }
  };
  const flushUl = () => {
    if (ulItems.length > 0) {
      blocks.push({ kind: 'ul', items: ulItems });
      ulItems = [];
    }
  };
  const flushOl = () => {
    if (olItems.length > 0) {
      blocks.push({ kind: 'ol', items: olItems });
      olItems = [];
    }
  };
  const flushAll = () => {
    flushParagraph();
    flushUl();
    flushOl();
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      flushAll();
      continue;
    }

    if (HR_RE.test(trimmed)) {
      flushAll();
      blocks.push({ kind: 'hr' });
      continue;
    }

    const headingMatch = HEADING_RE.exec(trimmed);
    if (headingMatch) {
      flushAll();
      blocks.push({
        kind: 'heading',
        level: headingMatch[1].length as 1 | 2 | 3 | 4,
        text: headingMatch[2].trim(),
      });
      continue;
    }

    const ulMatch = UL_ITEM_RE.exec(rawLine);
    if (ulMatch) {
      flushParagraph();
      flushOl();
      ulItems.push({
        text: ulMatch[2].trim(),
        depth: ulMatch[1].replace(/\t/g, '  ').length >= 2 ? 1 : 0,
      });
      continue;
    }

    const olMatch = OL_ITEM_RE.exec(rawLine);
    if (olMatch) {
      flushParagraph();
      flushUl();
      olItems.push({
        text: olMatch[2].trim(),
        depth: olMatch[1].replace(/\t/g, '  ').length >= 2 ? 1 : 0,
      });
      continue;
    }

    flushUl();
    flushOl();
    paragraphLines.push(trimmed);
  }

  flushAll();
  return blocks;
}

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  return parseInlineMarkdown(text).map((token, idx) => {
    const key = `${keyPrefix}-${idx}`;
    if (token.kind === 'bold') {
      return (
        <strong key={key} className="font-semibold text-[var(--color-ink)]">
          {token.value}
        </strong>
      );
    }
    if (token.kind === 'italic') {
      return (
        <em key={key} className="italic text-[var(--color-ink)]">
          {token.value}
        </em>
      );
    }
    if (token.kind === 'code') {
      return (
        <code
          key={key}
          className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-[var(--color-surface)] px-1.5 py-0.5 font-meta text-[0.76em] text-[var(--color-ink)]"
        >
          {token.value}
        </code>
      );
    }
    return token.value;
  });
}

interface BriefMarkdownProps {
  content: string;
}

/**
 * Zero-dependency safe Markdown renderer for Cowork Coordinator Briefs.
 * Renders strictly React elements with no `dangerouslySetInnerHTML`.
 */
export function BriefMarkdown({ content }: BriefMarkdownProps) {
  const blocks = parseBriefMarkdown(content);
  if (blocks.length === 0) return null;

  return (
    <div className="space-y-2.5 text-[0.84rem] leading-relaxed text-[var(--color-ink-secondary)]">
      {blocks.map((block, idx) => {
        const key = `bm-${idx}`;
        if (block.kind === 'hr') {
          return <hr key={key} className="border-t border-[var(--color-border)] my-3" />;
        }
        if (block.kind === 'heading') {
          if (block.level <= 2) {
            return (
              <h4
                key={key}
                className="font-editorial pt-1 text-[1.4rem] leading-tight text-[var(--color-ink)] first:pt-0"
              >
                {renderInline(block.text, key)}
              </h4>
            );
          }
          return (
            <h5
              key={key}
              className="pt-1.5 text-[0.82rem] font-semibold tracking-[-0.01em] text-[var(--color-ink)]"
            >
              {renderInline(block.text, key)}
            </h5>
          );
        }
        if (block.kind === 'ul') {
          return (
            <ul key={key} className="list-disc space-y-1 pl-5 text-[var(--color-ink)]">
              {block.items.map((item, itemIdx) => (
                <li
                  key={`${key}-li-${itemIdx}`}
                  className={
                    item.depth === 1
                      ? 'ml-4 list-[circle] marker:text-[var(--color-muted)]'
                      : 'marker:text-[var(--color-muted)]'
                  }
                >
                  {renderInline(item.text, `${key}-li-${itemIdx}`)}
                </li>
              ))}
            </ul>
          );
        }
        if (block.kind === 'ol') {
          return (
            <ol key={key} className="list-decimal space-y-1 pl-5 text-[var(--color-ink)]">
              {block.items.map((item, itemIdx) => (
                <li
                  key={`${key}-ol-${itemIdx}`}
                  className={
                    item.depth === 1
                      ? 'ml-4 marker:font-meta marker:text-[0.76rem] marker:text-[var(--color-muted)]'
                      : 'marker:font-meta marker:text-[0.76rem] marker:text-[var(--color-muted)]'
                  }
                >
                  {renderInline(item.text, `${key}-ol-${itemIdx}`)}
                </li>
              ))}
            </ol>
          );
        }
        return (
          <p key={key} className="text-[var(--color-ink)]">
            {block.lines.map((line, lineIdx) => (
              <span key={`${key}-ln-${lineIdx}`}>
                {lineIdx > 0 && <br />}
                {renderInline(line, `${key}-ln-${lineIdx}`)}
              </span>
            ))}
          </p>
        );
      })}
    </div>
  );
}
