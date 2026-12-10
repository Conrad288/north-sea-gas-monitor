// The About section (Phase 4.5): what the site is, the methods page, when the pipeline last checked, Sources &
// credits, the glossary and the keyboard shortcuts. The credits and the glossary used to sit in the map's bottom
// corner; they open the same dialogs from here.
import type {MetaFile} from '../../types/contracts';
import {Credits} from '../Credits';
import {Glossary} from '../Glossary';
import {Freshness} from '../panels/Panels';
import {METHODS_HASH} from '../methodsHash';
import {keyboardHelp} from './keys';
import {SECTION_LABELS, type SectionId} from './route';

/** About's first line: the claims the site already makes (the tour's last card), in one sentence. */
export const ABOUT_LEAD =
  'Norwegian gas supply to Europe from published data: what shippers have scheduled today, the outages in force, EU ' +
  'storage and the TTF price, with an event study of past outages and a simulator. It makes no forecast.';

interface AboutSectionProps {
  meta: MetaFile;
  sections: readonly SectionId[];
  /** The methods page exists (it needs event_study.json). */
  hasMethods: boolean;
}

export function AboutSection({meta, sections, hasMethods}: AboutSectionProps) {
  return (
    <section className="panel about" aria-label="About">
      <h2>About this site</h2>
      <p className="panel-lead about-lead">{ABOUT_LEAD}</p>
      <ul className="about-links">
        {hasMethods && (
          <li>
            {/* "./#methods": the same page, only the hash changes (see Panels.tsx, the methods link). */}
            <a href={`./${METHODS_HASH}`}>Methods</a>: how the price estimate and the simulator work, with every check
            and assumption.
          </li>
        )}
        <li>
          <Credits meta={meta} /> every dataset, its source and licence.
        </li>
        <li>
          <Glossary /> every term with a dotted underline.
        </li>
      </ul>
      <Freshness meta={meta} />
      <h3>Keyboard</h3>
      <p className="panel-detail about-keys">{keyboardHelp(sections, SECTION_LABELS)}</p>
    </section>
  );
}
