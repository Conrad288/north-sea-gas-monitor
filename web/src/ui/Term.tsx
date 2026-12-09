// A glossary term where it appears in the page: dotted underline, the definition (and its source) on hover and on
// keyboard focus. The words come from src/content/glossary.ts.
import type {ReactNode} from 'react';
import {GLOSSARY, type GlossaryEntry, type GlossaryId} from '../content/glossary';
import {Definition} from './Definition';

interface TermProps {
  id: GlossaryId;
  /** The words as they read in the sentence; the glossary's term when left out. */
  children?: ReactNode;
}

export function Term({id, children}: TermProps) {
  const entry: GlossaryEntry = GLOSSARY[id];
  return (
    <Definition term={children ?? entry.term}>
      {entry.definition}
      {entry.source && <span className="term-source">Source: {entry.source}</span>}
    </Definition>
  );
}
