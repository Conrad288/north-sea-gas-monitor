// The asset card (Phase 4.5): what the site knows about one asset, opened from "Find an asset". Its name and kind;
// today's nomination (landing points only); the simulator's sourced capacity, or "not modelled"; the outages in
// force on it; and "Simulate this". Only data the site already has (nominations, outages, simulator_params).
import {useEffect, useId, useLayoutEffect, useRef} from 'react';
import type {NominationsFile, Outage, SimAsset} from '../../types/contracts';
import {formatDay, formatMcmd, formatOsloTime} from '../../format';
import {capacityLine, KIND_SINGULAR, type AssetEntry} from './assets';

interface AssetCardProps {
  entry: AssetEntry;
  nominations: NominationsFile;
  outages: Outage[];
  /** The simulator's asset, undefined while its file loads, null when it has none. */
  simAsset: SimAsset | null | undefined;
  /** Closed: it is shrinking back into the search and takes no input. */
  leaving?: boolean;
  onSimulate: (id: string) => void;
  onClose: () => void;
}

export function AssetCard({entry, nominations, outages, simAsset, leaving = false, onSimulate, onClose}: AssetCardProps) {
  const titleId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  // A new asset: focus moves to its name, so a screen reader reads the card.
  useEffect(() => heading.current?.focus(), [entry.id]);
  // It grows out of the search that opened it, and closes back into it: the point it scales from (styles.css .asset-card).
  const card = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const from = document.querySelector('.asset-search')?.getBoundingClientRect();
    const area = card.current?.offsetParent?.getBoundingClientRect();
    if (!from || !area || !card.current) return;
    // offsetLeft and offsetTop, not its own rectangle: that one is already scaled.
    const x = from.left + from.width / 2 - area.left - card.current.offsetLeft;
    const y = from.top + from.height / 2 - area.top - card.current.offsetTop;
    card.current.style.transformOrigin = `${x}px ${y}px`;
  }, [leaving]);
  const exit = entry.kind === 'landing_point' ? nominations.exits.find((e) => e.id === entry.id) : undefined;
  return (
    <section
      ref={card}
      className={`asset-card${leaving ? ' leaving' : ''}`}
      inert={leaving}
      role="dialog"
      aria-modal="false"
      aria-labelledby={titleId}
      onKeyDown={(event) => {
        if (event.key === 'Escape') onClose();
      }}
    >
      <h2 id={titleId} ref={heading} tabIndex={-1}>
        {entry.name}
      </h2>
      <p className="asset-card-kind">{KIND_SINGULAR[entry.kind]}</p>
      <dl>
        {exit && (
          <>
            <dt>Nominated today</dt>
            <dd>
              <span className="num">{formatMcmd(exit.nomination_mcmd)}</span> mcm/d
              <span className="asset-card-source">
                Gassco, gas day <span className="num">{nominations.gas_day}</span>, updated {formatOsloTime(nominations.updated_at)}
              </span>
            </dd>
          </>
        )}
        <dt>Capacity</dt>
        <dd>{simAsset === undefined ? 'loading…' : capacityLine(simAsset)}</dd>
        <dt>Outages in force</dt>
        <dd>
          {outages.length === 0 ? (
            'none'
          ) : (
            <ul>
              {outages.map((o) => (
                <li key={o.id}>
                  <span className="num">{formatMcmd(o.volume_mcmd)}</span> mcm/d offline, {o.type}, until {formatDay(o.end)}
                </li>
              ))}
            </ul>
          )}
        </dd>
      </dl>
      <div className="asset-card-actions">
        {simAsset?.modelled ? (
          <button type="button" className="simulate-button" onClick={() => onSimulate(entry.id)}>
            Simulate this
          </button>
        ) : (
          simAsset !== undefined && <p className="panel-detail">Not in the simulator{simAsset?.reason ? `: ${simAsset.reason}` : '.'}</p>
        )}
        <button type="button" className="toolbar-button" onClick={onClose}>
          Close
        </button>
      </div>
    </section>
  );
}
