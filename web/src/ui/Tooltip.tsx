// The hover tooltip: what is under the mouse, in plain words. tooltipContent() is pure (tested in
// Tooltip.test.ts); the component only places the text next to the cursor.
import type {NetworkFeatureProperties} from '../types/contracts';
import type {LandingPointView} from '../map/layers';
import {formatMcmd} from '../format';

/** What the mouse is over: a network feature (field, pipeline, plant, hub) or a landing point with its flow. */
export type HoverTarget =
  | {kind: 'feature'; properties: NetworkFeatureProperties}
  | {kind: 'landing_point'; point: LandingPointView};

export interface TooltipContent {
  title: string;
  lines: string[];
  /** A longer remark from the data (flows.json `note`), shown in smaller type. */
  note?: string;
}

function featureContent(p: NetworkFeatureProperties): TooltipContent {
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

export const tooltipContent = (target: HoverTarget): TooltipContent =>
  target.kind === 'landing_point' ? landingPointContent(target.point) : featureContent(target.properties);

interface TooltipProps {
  target: HoverTarget;
  /** Cursor position in pixels, relative to the map. */
  x: number;
  y: number;
}

export function Tooltip({target, x, y}: TooltipProps) {
  const {title, lines, note} = tooltipContent(target);
  // Flip to the left of the cursor in the right half of the window, so the box stays on screen.
  const flip = x > window.innerWidth / 2;
  return (
    <div className="tooltip" style={{left: x, top: y, transform: `translate(${flip ? 'calc(-100% - 14px)' : '14px'}, 14px)`}}>
      <div className="tooltip-title">{title}</div>
      {lines.map((line) => (
        <div key={line}>{line}</div>
      ))}
      {note && <div className="tooltip-note">{note}</div>}
    </div>
  );
}
