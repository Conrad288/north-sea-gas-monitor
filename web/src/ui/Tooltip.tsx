// The hover tooltip: what is under the mouse, in plain words. tooltipContent() is pure (tested in
// Tooltip.test.ts); the component only places the text next to the cursor.
import type {NetworkFeatureProperties, Outage} from '../types/contracts';
import type {LandingPointView} from '../map/layers';
import type {Ring} from '../map/outages';
import type {FinalTrunk} from '../map/particles';
import {formatMcmd, formatOslo, formatUtc} from '../format';

/** What the mouse is over: a network feature (with its final trunk, if it is one), a landing point, or an outage ring. */
export type HoverTarget =
  | {kind: 'feature'; properties: NetworkFeatureProperties; trunk?: FinalTrunk}
  | {kind: 'landing_point'; point: LandingPointView}
  | {kind: 'outage'; ring: Ring};

/** One outage inside a ring's tooltip. */
export interface TooltipItem {
  heading: string;
  lines: string[];
}

export interface TooltipContent {
  title: string;
  lines: string[];
  /** A longer remark from the data (flows.json `note`), shown in smaller type. */
  note?: string;
  items?: TooltipItem[];
}

/** What the particles on a pipeline mean: direction only, the trunk's flow, or nothing (direction unknown). */
function particleLine(p: NetworkFeatureProperties, trunk: FinalTrunk | undefined): string | null {
  if (p.direction === 'unknown') return 'Flow direction not known: no particles';
  if (!trunk) return null;
  const stretch = `Last ${Math.round(trunk.lengthKm)} km into ${trunk.landingPointName}`;
  if (trunk.flowMcmd === null) return `${stretch}: no flow value, particles show direction only`;
  if (trunk.flowMcmd <= 0) return `${stretch}: no flow on the latest gas day, so no particles`;
  return `${stretch}: particle density = its flow (${formatMcmd(trunk.flowMcmd)} mcm/d)`;
}

function featureContent(p: NetworkFeatureProperties, trunk: FinalTrunk | undefined): TooltipContent {
  switch (p.type) {
    case 'field':
      return {title: p.name, lines: ['Gas field', `Status: ${p.status ?? 'unknown'}`]};
    case 'plant':
      return {title: p.name, lines: ['Gas plant']};
    case 'hub':
      return {title: p.name, lines: ['Hub: a platform where gas changes pipeline']};
    case 'pipeline': {
      const lines = ['Pipeline', p.gassled === false ? 'Outside Gassled (UK system)' : 'Gassled route'];
      if (p.geometry_quality === 'schematic') lines.push('Schematic: drawn, not surveyed');
      const particles = particleLine(p, trunk);
      if (particles) lines.push(particles);
      return {title: p.name, lines};
    }
    default:
      // Landing points are drawn from flows (the other branch); groups are not drawn at all.
      return {title: p.name, lines: [p.type]};
  }
}

function landingPointContent(lp: LandingPointView): TooltipContent {
  const lines = [`Landing point${lp.country ? `, ${lp.country}` : ''}`];
  if (lp.flowMcmd === null) {
    lines.push(`No data for gas day ${lp.gasDay}`);
  } else {
    const provisional = lp.status === 'Provisional' ? ' (provisional)' : '';
    lines.push(`${formatMcmd(lp.flowMcmd)} mcm/d on gas day ${lp.gasDay}${provisional}`);
  }
  if (!lp.inNorwayTotal) lines.push('Not in the Norway total');
  return {title: lp.name, lines, note: lp.note ?? undefined};
}

/** "2026-12-01 05:00 → 2027-01-01 05:00 UTC": dates and times as stored. */
const utcRange = (o: Outage) => `${formatUtc(o.start).slice(0, -4)} → ${formatUtc(o.end)}`;
const osloRange = (o: Outage) => `${formatOslo(o.start).slice(0, -5)} → ${formatOslo(o.end)}`;
const typeName = (o: Outage) => (o.type === 'unplanned' ? 'Unplanned' : 'Planned');

/** A ring lists at most this many outages; the rest are in the outage panel. */
const MAX_ITEMS = 5;

export function outageItem(o: Outage): TooltipItem {
  return {
    heading: `${typeName(o)} · ${formatMcmd(o.volume_mcmd)} mcm/d unavailable${o.status === 'Dismissed' ? ' · Dismissed' : ''}`,
    lines: [utcRange(o), osloRange(o), `Last update ${formatUtc(o.updated_at)}`, `UMM ${o.id} (${o.asset_name})`],
  };
}

function ringContent(ring: Ring): TooltipContent {
  const n = ring.outages.length;
  const what = ring.dismissed ? `Dismissed: ${n} withdrawn message${n === 1 ? '' : 's'}, not in force` : `${n} outage${n === 1 ? '' : 's'} in force`;
  const items = ring.outages.slice(0, MAX_ITEMS).map(outageItem);
  const more = n - items.length;
  return {
    title: ring.name,
    lines: [`${what} · ${formatMcmd(ring.totalMcmd)} mcm/d unavailable`],
    items,
    note: more > 0 ? `+ ${more} more in the outage panel` : undefined,
  };
}

export function tooltipContent(target: HoverTarget): TooltipContent {
  if (target.kind === 'landing_point') return landingPointContent(target.point);
  if (target.kind === 'outage') return ringContent(target.ring);
  return featureContent(target.properties, target.trunk);
}

interface TooltipProps {
  target: HoverTarget;
  /** Cursor position in pixels, relative to the map. */
  x: number;
  y: number;
  /** Width of the map area, to flip the box left of the cursor in its right half. */
  width: number;
}

export function Tooltip({target, x, y, width}: TooltipProps) {
  const {title, lines, note, items} = tooltipContent(target);
  // Flip to the left of the cursor in the right half of the map, so the box stays on screen.
  const flip = x > width / 2;
  return (
    <div className="tooltip" style={{left: x, top: y, transform: `translate(${flip ? 'calc(-100% - 14px)' : '14px'}, 14px)`}}>
      <div className="tooltip-title">{title}</div>
      {lines.map((line) => (
        <div key={line}>{line}</div>
      ))}
      {items?.map((item) => (
        <div className="tooltip-item" key={item.lines.at(-1)}>
          <div className="tooltip-item-heading">{item.heading}</div>
          {item.lines.map((line) => (
            <div className="num-line" key={line}>
              {line}
            </div>
          ))}
        </div>
      ))}
      {note && <div className="tooltip-note">{note}</div>}
    </div>
  );
}
