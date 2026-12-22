// The price outlook in the Price section (Phase 4.7): how far the current TTF contract has typically moved, as ranges
// around the last close, up to its last trading day. Always a range, never a line or a direction (docs/design.md,
// "Price outlook"). Every number comes from price_outlook.json.
import type {MetaFile, OutlookLevel, PriceOutlookFile} from '../../types/contracts';
import {formatDay} from '../../format';
import {OutlookFan} from '../charts/Charts';
import {METHODS_HASH} from '../methodsHash';
import {AsOf, MoreDetail, Panel} from '../panels/Panels';
import type {ViewMode} from '../viewMode';
import {bandAt, HORIZON_NAMES, horizonName, leadSentence, pText, rangeText, share, testedSentence, titleParts, volatilityText} from './outlook';

/** The 1-week and to-expiry ranges as numbers. Simple: 80 and 95%; Trader: all three. */
function RangeTable({outlook, levels}: {outlook: PriceOutlookFile; levels: OutlookLevel[]}) {
  return (
    <table className="estimate-table outlook-ranges">
      <thead>
        <tr>
          <th scope="col">Close on, EUR/MWh</th>
          {levels.map((level) => <th key={level} scope="col">{level}%</th>)}
        </tr>
      </thead>
      <tbody>
        {outlook.horizons.map((h) => (
          <tr key={h.id}>
            <th scope="row">
              {horizonName(outlook, h)}
              {h.target_date && <span className="outlook-date"> {formatDay(h.target_date)}</span>}
            </th>
            {h.bands.length > 0 ? (
              levels.map((level) => <td key={level} className="num">{rangeText(bandAt(h.bands, level)!)}</td>)
            ) : (
              <td colSpan={levels.length} className="outlook-none">{h.unavailable_reason}</td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The backtest in brief: coverage, Kupiec p and width per horizon and level (the methods page adds the years). */
function CoverageTable({outlook}: {outlook: PriceOutlookFile}) {
  return (
    <table className="estimate-table">
      <caption>Backtest since {outlook.backtest.first_origin}: how often the range held</caption>
      <thead>
        <tr>
          <th scope="col">Range</th>
          <th scope="col">Held</th>
          <th scope="col">n</th>
          <th scope="col">Kupiec p</th>
          <th scope="col">Width</th>
        </tr>
      </thead>
      <tbody>
        {outlook.backtest.rows.map((r) => (
          <tr key={`${r.horizon}-${r.level}`}>
            <th scope="row">{HORIZON_NAMES[r.horizon]}, {r.level}%</th>
            <td className="num">{share(r.coverage)}</td>
            <td className="num">{r.n}</td>
            <td className="num">{pText(r.kupiec_p)}</td>
            <td className="num">{r.mean_width.toFixed(1)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function OutlookPanel({outlook, meta, mode}: {outlook: PriceOutlookFile; meta: MetaFile; mode: ViewMode}) {
  const trader = mode === 'trader';
  const entry = meta.datasets.price_outlook;
  const [title, label] = titleParts(outlook);
  return (
    <Panel
      title={title}
      // The label, not a number: shown even when the panel is folded.
      summary={<span className="outlook-label">{label}</span>}
      // Yahoo's "unofficial" label and GIE's credit (the challenger reads AGSI+ storage), checked in load.ts.
      source={<>{entry?.credit}<AsOf timestamp={entry?.as_of} /></>}
    >
      {/* The lead holds the main range, then the fan: both above the fold at 1366x768 (web/e2e/fold.spec.ts). */}
      <p className="panel-lead outlook-lead">
        {leadSentence(outlook, trader)
          .split(/(\d+\.\d{2})/)
          .map((part, i) => (i % 2 ? <span key={i} className="num">{part}</span> : part))}
      </p>
      {outlook.fan.length > 0 && <OutlookFan close={outlook.close} closeDate={outlook.close_date} fan={outlook.fan} />}
      <RangeTable outlook={outlook} levels={trader ? [50, 80, 95] : [80, 95]} />
      {trader ? (
        <>
          <p className="panel-detail outlook-after">{volatilityText(outlook)}</p>
          <MoreDetail>
            <CoverageTable outlook={outlook} />
            <p className="panel-detail">
              Kupiec: p below 0.05 rejects the stated coverage; tested on windows that do not overlap. Width: mean, EUR/MWh.
            </p>
            <p className="panel-detail">{outlook.challenger.verdict}</p>
            <p className="panel-detail">{outlook.forward_curve_reason}</p>
          </MoreDetail>
        </>
      ) : (
        <p className="panel-detail outlook-after">{testedSentence(outlook)}</p>
      )}
      <p className="panel-detail methods-link">
        {/* "./#methods": see EventStudyPanel's link. */}
        <a href={`./${METHODS_HASH}`}>How this range is made and tested</a>, under &quot;Price outlook&quot;.
      </p>
    </Panel>
  );
}
