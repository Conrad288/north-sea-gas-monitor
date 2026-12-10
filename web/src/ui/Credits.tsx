// "Sources & credits": one button that opens every credit the site owes, in one place. Sodir's licence text (NLOD)
// and every dataset's source come from meta.json, so the pipeline that writes a dataset also writes its credit.
// GIE's credit also stays on the storage panel, next to its figure; the price label on the TTF panel.
import {useRef} from 'react';
import type {MetaFile} from '../types/contracts';
import {formatUtc} from '../format';

/** The order the credits are listed in, by meta.json dataset id; ids not listed here follow, in file order. */
const ORDER = ['network', 'nominations', 'flows', 'outages', 'storage', 'prices', 'event_study'];

export interface CreditLine {
  id: string;
  name: string;
  sourceUrl: string;
  credit: string | null;
  asOf: string;
}

/** One line per meta.json dataset, in ORDER. */
export function creditLines(meta: MetaFile): CreditLine[] {
  const ids = Object.keys(meta.datasets).sort((a, b) => {
    const [i, j] = [ORDER.indexOf(a), ORDER.indexOf(b)];
    return (i < 0 ? ORDER.length : i) - (j < 0 ? ORDER.length : j);
  });
  return ids.map((id) => {
    const entry = meta.datasets[id]!;
    return {id, name: entry.name, sourceUrl: entry.source_url, credit: entry.credit ?? null, asOf: entry.as_of};
  });
}

export function Credits({meta}: {meta: MetaFile}) {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button type="button" className="corner-button" onClick={() => dialog.current?.showModal()}>
        Sources &amp; credits
      </button>
      {/* <dialog> + showModal(): the browser keeps focus inside, Escape closes it, focus returns to the button. */}
      <dialog ref={dialog} className="dialog credits" aria-labelledby="credits-title">
        <h2 id="credits-title">Sources &amp; credits</h2>
        <ul>
          {creditLines(meta).map((line) => (
            <li key={line.id}>
              <span className="credits-name">{line.name}</span>
              {line.credit && <span className="credits-text">{line.credit}</span>}
              <span className="credits-meta">
                <a href={line.sourceUrl} target="_blank" rel="noreferrer">{line.sourceUrl.replace(/^https?:\/\//, '')}</a>
                {' · '}as of <span className="num">{formatUtc(line.asOf)}</span>
              </span>
            </li>
          ))}
          <li>
            <span className="credits-name">Land and coastline</span>
            <span className="credits-text">Made with Natural Earth. Free vector and raster map data.</span>
            <span className="credits-meta">
              <a href="https://www.naturalearthdata.com" target="_blank" rel="noreferrer">naturalearthdata.com</a>
            </span>
          </li>
        </ul>
        <p className="credits-note">
          Every figure on this site is a published number or a sum of published numbers; nothing is forecast. The page
          loads only its own files: no fonts, tiles or analytics from other sites.
        </p>
        <form method="dialog">
          <button type="submit" className="dialog-close">Close</button>
        </form>
      </dialog>
    </>
  );
}
