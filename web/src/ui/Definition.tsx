// A term with its definition: dotted underline, the definition in a small box on hover AND on keyboard focus.
// Used by the headline, the glossary terms (Term.tsx) and the "coming soon" button. WCAG 1.4.13: the box stays while the pointer is over it, and Escape
// closes it without moving focus.
import {useId, useLayoutEffect, useRef, useState, type ReactNode} from 'react';

interface DefinitionProps {
  /** The words in the text that carry the definition. */
  term: ReactNode;
  /** The definition: plain words, optionally a source line. */
  children: ReactNode;
  /** Extra class on the wrapper, e.g. to place the box above instead of below. */
  className?: string;
  /** Class for the button instead of the dotted-underline term look (e.g. a real button that is not ready yet). */
  buttonClassName?: string;
  /**
   * A control that exists but does nothing yet: aria-disabled, not `disabled`, so it can still take keyboard focus
   * and show its box saying why.
   */
  unavailable?: boolean;
}

export function Definition({term, children, className, buttonClassName, unavailable}: DefinitionProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const tip = useRef<HTMLSpanElement>(null);
  // The box opens from the term, and closes back into it: scale it from the point under the term.
  useLayoutEffect(() => {
    const box = tip.current?.offsetParent?.getBoundingClientRect(); // null while the box is closed
    if (!open || !box || !button.current || !tip.current) return;
    const term = button.current.getBoundingClientRect();
    tip.current.style.transformOrigin = `${term.left + term.width / 2 - box.left - tip.current.offsetLeft}px 0`;
  }, [open]);
  return (
    <span
      className={`term${open ? ' open' : ''}${className ? ` ${className}` : ''}`}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        ref={button}
        type="button"
        className={buttonClassName ?? 'term-button'}
        aria-describedby={id}
        aria-disabled={unavailable || undefined}
        aria-expanded={unavailable ? undefined : open}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') setOpen(false);
        }}
      >
        {term}
      </button>
      <span role="tooltip" ref={tip} id={id} className="term-tip">
        {children}
      </span>
    </span>
  );
}
