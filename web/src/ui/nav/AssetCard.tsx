// The asset card (Phase 4.5): what the site knows about one asset, opened from "Find an asset". Its name and kind;
// today's nomination (landing points only); the simulator's sourced capacity, or "not modelled"; the outages in
// force on it; and "Simulate this". Only data the site already has (nominations, outages, simulator_params).
import {useEffect, useId, useRef} from 'react';
import type {NominationsFile, Outage, SimAsset} from '../../types/contracts';
import {formatDay, formatMcmd, formatOsloTime} from '../../format';
import {capacityLine, KIND_SINGULAR, type AssetEntry} from './assets';

interface AssetCardProps {
  entry: AssetEntry;
  nominations: NominationsFile;
  outages: Outage[];
  /** The simulator's asset, undefined while its file loads, null when it has none. */
  simAsset: SimAsset | null | undefined;
  onSimulate: (id: string) => void;
  onClose: () => void;
}

export function AssetCard({entry, nominations, outages, simAsset, onSimulate, onClose}: AssetCardProps) {
  const titleId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  // A new asset: focus moves to its name, so a screen reader reads the card.
  useEffect(() => heading.current?.focus(), [entry.id]);
  const exit = entry.kind === 'landing_point' ? nominations.exits.find((e) => e.id === entry.id) : undefined;
  return (
    <section
      className="asset-card"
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
