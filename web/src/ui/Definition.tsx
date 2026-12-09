// A term with its definition: dotted underline, the definition in a small box on hover AND on keyboard focus.
// Used by the headline and the glossary. WCAG 1.4.13: the box stays while the pointer is over it, and Escape
// closes it without moving focus.
import {useId, useState, type ReactNode} from 'react';

interface DefinitionProps {
  /** The words in the text that carry the definition. */
  term: ReactNode;
  /** The definition: plain words, optionally a source line. */
  children: ReactNode;
  /** Extra class on the wrapper, e.g. to place the box above instead of below. */
  className?: string;
}

export function Definition({term, children, className}: DefinitionProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <span
      className={`term${open ? ' open' : ''}${className ? ` ${className}` : ''}`}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        className="term-button"
        aria-describedby={id}
        aria-expanded={open}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') setOpen(false);
        }}
      >
        {term}
      </button>
      <span role="tooltip" id={id} className="term-tip">
        {children}
      </span>
    </span>
  );
}
