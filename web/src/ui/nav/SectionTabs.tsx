// The section tabs (Phase 4.5): Today, Storage, Price, Simulate, About. The WAI-ARIA tabs pattern: a tablist of tab
// buttons, the open one aria-selected and the only one in the Tab order; Left and Right move between them (wrapping),
// Home and End to the first and last, and moving also opens the tab (keys.ts nextTabIndex). Keys 1-5 open them from
// anywhere (App.tsx, keys.ts keyAction). On a wide screen the tabs sit at the top of the side panel; on a phone they
// are the bar along the bottom of the screen, each with an icon over its label.
import {useRef, type KeyboardEvent, type ReactNode} from 'react';
import {nextTabIndex} from './keys';
import {SECTION_LABELS, type SectionId} from './route';
import {Pill} from '../Pill';

export const tabId = (id: SectionId): string => `tab-${id}`;
export const panelId = (id: SectionId): string => `panel-${id}`;

/** One small line icon per section, drawn in the text colour (decorative: the label says it). */
export function SectionIcon({id}: {id: SectionId}) {
  const shapes: Record<SectionId, ReactNode> = {
    // A pipeline coming ashore: a line ending in a landing point.
    today: (
      <>
        <path d="M1.5 4.5h5l3 7h3" />
        <circle cx="13.5" cy="11.5" r="1.6" />
      </>
    ),
    // A storage tank.
    storage: (
      <>
        <ellipse cx="8" cy="4" rx="5" ry="2" />
        <path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4" />
      </>
    ),
    // A price line.
    price: <path d="M1.5 12.5l4-4.5 3 2.5 6-7" />,
    // Two sliders: change the inputs.
    simulate: (
      <>
        <path d="M2 5h12M2 11h12" />
        <circle cx="5.5" cy="5" r="1.8" />
        <circle cx="10.5" cy="11" r="1.8" />
      </>
    ),
    // "i" in a circle.
    about: (
      <>
        <circle cx="8" cy="8" r="6.5" />
        <path d="M8 7v4.5M8 4.6v.2" />
      </>
    ),
  };
  return (
    <svg className="icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      {shapes[id]}
    </svg>
  );
}

interface SectionTabsProps {
  sections: readonly SectionId[];
  active: SectionId;
  onSelect: (id: SectionId) => void;
  /** Tabs the guided tour points at (outlined while its card shows). */
  highlight?: readonly SectionId[];
}

export function SectionTabs({sections, active, onSelect, highlight = []}: SectionTabsProps) {
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const next = nextTabIndex(event.key, index, sections.length);
    if (next === null) return;
    event.preventDefault();
    buttons.current[next]?.focus();
    onSelect(sections[next]!);
  };
  return (
    <div className="tabs" role="tablist" aria-label="Sections">
      <Pill index={sections.indexOf(active)} count={sections.length} />
      {sections.map((id, index) => (
        <button
          key={id}
          ref={(element) => {
            buttons.current[index] = element;
          }}
          type="button"
          role="tab"
          id={tabId(id)}
          className={`tab${highlight.includes(id) ? ' tour-highlight' : ''}`}
          aria-selected={id === active}
          aria-controls={panelId(id)}
          aria-keyshortcuts={String(index + 1)}
          tabIndex={id === active ? 0 : -1}
          onClick={() => onSelect(id)}
          onKeyDown={(event) => onKeyDown(event, index)}
        >
          <SectionIcon id={id} />
          <span className="tab-label">{SECTION_LABELS[id]}</span>
        </button>
      ))}
    </div>
  );
}
