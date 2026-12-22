// The methods page (#methods): how the "What happens to the price?" numbers were made, with every check. Every
// estimate, count and date on it comes from event_study.json (and meta.json for the credit), so the page cannot
// drift from the data. The prose says what each number is; docs/analysis.md has the full frozen specification.
import {useEffect, useRef} from 'react';
import type {Estimate, EventStudyFile, MetaFile, PriceOutlookFile} from '../types/contracts';
import {formatSigned} from '../format';
import {EventTimeCharts} from './charts/Charts';
import {EVENT_TIME_TITLES} from './panels/Panels';
import {betaUnit, coefficientCell, leadSentence, sampleYears, signedPp, stepWords} from './panels/eventStudy';
import {OutlookMethods} from './outlook/OutlookMethods';
import {SimulatorMethods} from './sim/SimulatorMethods';

const REPO = 'https://github.com/Conrad288/north-sea-gas-monitor';

/** "2 / 3 / 0": events dropped for a roll, for missing controls, for another reason. */
const excludesZero = (c: {ci_low: number; ci_high: number}) => c.ci_low > 0 || c.ci_high < 0;

const dropped = (e: Estimate) => `${e.dropped.roll} / ${e.dropped.controls} / ${e.dropped.other}`;

/** A table of estimates: the main horizons, the robustness grid, the placebo and the post-hoc checks. */
function EstimateTable({rows, caption, showNote = true}: {rows: Estimate[]; caption: string; showNote?: boolean}) {
  return (
    <div className="table-scroll">
      <table className="methods-table">
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Run</th>
            <th scope="col">h</th>
            <th scope="col">n</th>
            <th scope="col">β [95% band]</th>
            <th scope="col">γ [95% band]</th>
            <th scope="col">R²</th>
            <th scope="col">SE</th>
            <th scope="col">Dropped</th>
            {showNote && <th scope="col">Note</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.id}>
              <th scope="row">{e.label}</th>
              <td className="num">{e.h}</td>
              <td className="num">{e.n}</td>
              <td className="num">{coefficientCell(e.beta.estimate, e.beta.ci_low, e.beta.ci_high)}</td>
              <td className="num">{coefficientCell(e.gamma.estimate, e.gamma.ci_low, e.gamma.ci_high, 3)}</td>
              <td className="num">{e.r2.toFixed(2)}</td>
              <td>{e.se_type === 'cluster' ? `clustered (${e.n_clusters})` : 'HC3'}</td>
              <td className="num">{dropped(e)}</td>
              {showNote && (
                <td>
                  {[e.note, e.max_leverage >= 0.999 ? 'leverage 1 (see below)' : null]
                    .filter(Boolean)
                    .join('; ')}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function MethodsPage({study, outlook, meta}: {study: EventStudyFile; outlook: PriceOutlookFile | null; meta: MetaFile}) {
  const heading = useRef<HTMLHeadingElement>(null);
  // A new page for a screen reader: move focus to its title (and to the top) when it opens.
  useEffect(() => {
    heading.current?.focus();
    window.scrollTo(0, 0);
  }, []);
  const {sample, main, calculator: calc, permutation: perm, power, placebo} = study;
  const entry = meta.datasets.event_study;
  const years = sampleYears(study);
  const short = study.frozen_commit.slice(0, 7);
  const [mainCurve, placeboCurve] = study.event_time;
  // Every β and γ band on the page: how many exclude 0, against the 1 in 20 expected by chance at 95%.
  const bands = [...study.horizons, ...study.robustness, placebo].flatMap((e) => [e.beta, e.gamma]);
  const excluding = bands.filter(excludesZero).length;

  return (
    <main className="methods" aria-labelledby="methods-title">
      <p className="methods-back">
        <a href="#">← Back to the map</a>
      </p>
      <h1 id="methods-title" ref={heading} tabIndex={-1}>
        What happens to the price? How it was estimated
      </h1>
      <p className="methods-lead">{leadSentence(study, false)}</p>
      <p>
        <strong>The question.</strong> How much did the TTF front-month price move on the day Gassco first announced an
        unplanned outage, per 10 mcm/d of capacity lost, and did that move depend on how full EU storage was against
        its 5-year average? Every number here is a historical average over day 0s from{' '}
        <span className="num">{sample.first_day0}</span> to <span className="num">{sample.last_day0}</span>. None is a
        forecast.
      </p>
      <p>
        <strong>Written down before any estimate.</strong> The sample rules, the model, and every robustness and placebo
        run were frozen on <span className="num">{study.frozen_on}</span>, in{' '}
        <a href={`${REPO}/commit/${study.frozen_commit}`} target="_blank" rel="noreferrer">
          commit <span className="num">{short}</span>
        </a>
        , before a single regression ran. In brief:
      </p>
      <ul className="methods-spec">
        {study.spec.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <p>
        The full specification, and what was found afterwards, is in{' '}
        <a href={entry?.source_url ?? `${REPO}/blob/main/docs/analysis.md`} target="_blank" rel="noreferrer">
          docs/analysis.md
        </a>
        .
      </p>

      <h2>The events</h2>
      <p>
        An event is one outage incident (its follow-up messages included) and type. It counts from its first message,
        the moment the market could first know. Only unplanned outages of at least{' '}
        <span className="num">{sample.threshold_mcmd}</span> mcm/d in the first message are used. Of events within{' '}
        <span className="num">{sample.overlap_window_days}</span> trading days of each other only the first is kept, so
        that no two events share a price window.
      </p>
      <div className="table-scroll">
        <table className="methods-table counts-table">
          <caption>From messages to the sample</caption>
          <tbody>
            {sample.counts.map((c) => (
              <tr key={c.step} className={c.step === 'main sample' ? 'total' : undefined}>
                <th scope="row">{stepWords(c.step, study)}</th>
                <td className="num">{c.n.toLocaleString('en-GB')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Of these <span className="num">{sample.n_events}</span> events, <span className="num">{main.n}</span> enter the
        day-0 regression: <span className="num">{main.dropped.roll}</span> cross a contract roll and{' '}
        <span className="num">{main.dropped.controls}</span> have no Brent or EUA close for the window
        {main.dropped.other > 0 ? <>, <span className="num">{main.dropped.other}</span> for another reason</> : null}. The
        day-by-day charts use all <span className="num">{sample.n_events}</span>, each on the days it has.
      </p>
      <p>
        <strong>Which day is day 0.</strong> ICE Endex fixes the end-of-day TTF settlement in a window that opens at{' '}
        <span className="num">{sample.cutoff}</span> time, and the daily close used here is that settlement. A message
        published at or after that time, or on a day without a close, counts from the next trading day.
      </p>

      <h2>The model</h2>
      <p className="formula">r = α + β · Lost + γ · (Lost × StorageGap) + controls + error</p>
      <ul>
        <li>
          <strong>r</strong>: the front-month log return in %, from the close before day 0 to the close of day 0 (h = 1)
          or of day h − 1. A window that crosses a contract roll is dropped: Yahoo keeps no history of the expired
          contract.
        </li>
        <li>
          <strong>Lost</strong>: the first message's unavailable capacity in units of{' '}
          <span className="num">{calc.lost_unit_mcmd}</span> mcm/d.
        </li>
        <li>
          <strong>StorageGap</strong>: EU storage % full minus its 5-year average for the same day, in percentage points,
          on the gas day before day 0.
        </li>
        <li>
          <strong>Controls</strong>: Brent and EUA carbon returns over the same window, month and weekday of day 0.
        </li>
        <li>Ordinary least squares with HC3 robust standard errors; 95% bands from the t distribution.</li>
      </ul>

      <h2>Result</h2>
      <p>
        Main specification (h = 1): β = <span className="num">{coefficientCell(main.beta.estimate, main.beta.ci_low, main.beta.ci_high)}</span>{' '}
        {betaUnit(main)}, p = <span className="num">{main.beta.p.toFixed(2)}</span>; γ ={' '}
        <span className="num">{coefficientCell(main.gamma.estimate, main.gamma.ci_low, main.gamma.ci_high, 3)}</span> per
        percentage point of storage; n = <span className="num">{main.n}</span>, R² ={' '}
        <span className="num">{main.r2.toFixed(2)}</span>. {main.significant ? 'β’s 95% band excludes 0.' : 'β’s 95% band includes 0: no clear effect.'}
      </p>
      <EstimateTable rows={study.horizons} caption="The main rules over 1, 3 and 5 trading days" showNote={false} />
      <p>
        <strong>How big an effect could this sample see?</strong> With{' '}
        <span className="num">{power.n}</span> events and the TTF's daily volatility of{' '}
        <span className="num">{power.sigma_daily_pct.toFixed(1)}%</span>, the smallest average effect found 80% of the
        time (two-sided test at 5%) is about <span className="num">{power.mde_pct_per_10_mcmd.toFixed(1)}%</span> per 10
        mcm/d (a rough cross-check from volatility alone: <span className="num">{power.mde_analytic.toFixed(1)}%</span>).
        A smaller true effect would usually go unseen: “no clear effect” is not “no effect”.
      </p>
      <p>
        <strong>The panel's number</strong> is α + β·Lost + γ·Lost·StorageGap with the controls at their averages, and
        its band comes from the covariance of the three. The data covers outages of{' '}
        <span className="num">{calc.lost_range_mcmd[0].toFixed(0)}–{calc.lost_range_mcmd[1].toFixed(0)}</span> mcm/d and
        storage from <span className="num">{signedPp(calc.gap_range_pp[0])}</span> to{' '}
        <span className="num">{signedPp(calc.gap_range_pp[1])}</span> against normal; outside that the panel shows no
        number, only the closest real outages. On gas day <span className="num">{calc.today_gap_day}</span> EU storage was{' '}
        <span className="num">{signedPp(calc.today_gap_pp)}</span> against normal.
      </p>

      <h2>Around the news, day by day</h2>
      {mainCurve && placeboCurve && (
        <>
          <EventTimeCharts curves={study.event_time} titles={EVENT_TIME_TITLES} caption="Mean move since the close before the news, %, with 95% band" />
          <details className="methods-details">
            <summary>The same numbers as a table</summary>
            <div className="table-scroll">
              <table className="methods-table">
                <caption>Mean cumulative move since the close before day 0, % [95% bootstrap band]</caption>
                <thead>
                  <tr>
                    <th scope="col">Day</th>
                    <th scope="col">{EVENT_TIME_TITLES[0]} (n = {mainCurve.n_events})</th>
                    <th scope="col">{EVENT_TIME_TITLES[1]} (n = {placeboCurve.n_events})</th>
                  </tr>
                </thead>
                <tbody>
                  {mainCurve.points.map((p, i) => {
                    const q = placeboCurve.points[i]!;
                    return (
                      <tr key={p.day}>
                        <th scope="row" className="num">{p.day === 0 ? '0' : formatSigned(p.day, 0)}</th>
                        <td className="num">{coefficientCell(p.mean, p.lower, p.upper)}</td>
                        <td className="num">{coefficientCell(q.mean, q.lower, q.upper)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}

      <h2>Robustness: listed before estimation</h2>
      <p>
        Each row changes one thing against the main specification. The grid shows whether the main estimate is stable.
        It is not a search for a significant row, and no row replaces the main estimate. Dropped: events left out for
        a roll / for missing controls / for another reason.
      </p>
      <EstimateTable rows={study.robustness} caption="Robustness grid (h = 1 unless stated)" />

      <h2>Placebos</h2>
      <p>
        <strong>Planned maintenance announced at least a week ahead</strong> should not move the price on the day it is
        announced: β = <span className="num">{coefficientCell(placebo.beta.estimate, placebo.beta.ci_low, placebo.beta.ci_high)}</span>,
        γ = <span className="num">{coefficientCell(placebo.gamma.estimate, placebo.gamma.ci_low, placebo.gamma.ci_high, 3)}</span>{' '}
        (p = <span className="num">{placebo.gamma.p.toFixed(2)}</span>), n = <span className="num">{placebo.n}</span>.
      </p>
      <p>
        <strong>Many bands, some by chance.</strong> The main, robustness and placebo runs above give{' '}
        <span className="num">{bands.length}</span> β and γ bands. <span className="num">{excluding}</span> of them{' '}
        {excluding === 1 ? 'excludes' : 'exclude'} 0; at 95%, about <span className="num">{(bands.length / 20).toFixed(1)}</span> would by chance alone,
        with no effect at all. Such a band is reported as found, not read as a discovery.
      </p>
      <p>
        <strong>Random dates.</strong> The same outages were given day 0s drawn at random{' '}
        <span className="num">{perm.n_draws.toLocaleString('en-GB')}</span> times, from{' '}
        <span className="num">{perm.n_days_pool.toLocaleString('en-GB')}</span> trading days. The real β is above{' '}
        <span className="num">{perm.percentile.toFixed(0)}%</span> of the random-date βs (two-sided p ={' '}
        <span className="num">{perm.p_two_sided.toFixed(2)}</span>); 95% of them lie between{' '}
        <span className="num">{formatSigned(perm.draws_low, 2)}</span> and{' '}
        <span className="num">{formatSigned(perm.draws_high, 2)}</span>.
      </p>

      <h2>What this does and doesn&apos;t show</h2>
      <ul>
        {study.findings.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>

      <h2>Found after estimation</h2>
      <p>None of these changes a number above; each is in docs/analysis.md under “Deviations from the frozen spec”.</p>
      <ul>
        <li>
          One event in the sample is not news: Hammerfest LNG's 2020 fire (incident 2020-16), whose first message the
          ACER export dates to 1 December 2021, more than a year after the outage began. Without it:
        </li>
      </ul>
      <EstimateTable rows={study.post_hoc} caption="Post-hoc check (not the result)" showNote={false} />
      <ul>
        <li>
          Leverage 1: in the threshold-20 row some events are alone in their month, so their month dummies fit them
          exactly. They add nothing to β or its standard error. In the duration row incident 2020-16, with an expected
          duration of more than a year, sets the slope on its own.
        </li>
        <li>
          Yahoo lists an unchanged close on Easter Mondays and 26 December, when ICE Endex is closed. Events with day 0
          on Easter Monday drop out at h = 1 anyway (there is no EUA close that day); at h = 3 and 5 their windows hold
          one real trading day fewer.
        </li>
      </ul>

      <h2>Weaknesses</h2>
      <p>The three main ones close the list above (the instrument, the timing, power and data quality). Also:</p>
      <ul>
        <li>
          Few events: {sample.n_events} in {years} ({main.n} in the day-0 regression). The bands are wide, and an effect of about{' '}
          {power.mde_pct_per_10_mcmd.toFixed(0)}% per 10 mcm/d or less would usually go unseen.
        </li>
        <li>
          The price is Yahoo's TTF=F (the NYMEX listing of the TTF contract), an unofficial source, on the US trading
          calendar. Windows across a contract roll are dropped.
        </li>
        <li>
          The first message's capacity is what Gassco expected, not what was lost. Many outages ended sooner or later
          than announced.
        </li>
        <li>
          Other news on the same day (weather, LNG, politics) is in the error term. The controls take out only the
          broad energy and carbon market moves.
        </li>
        <li>
          Day 0 assumes the market learned of the outage from Gassco's message. Traders sometimes hear sooner, which
          would push part of the move before day 0.
        </li>
      </ul>

      <h2>Sources</h2>
      <p className="methods-credit">{entry?.credit}</p>
      <p>
        Code: <a href={`${REPO}/blob/main/pipeline/analysis/event_study.py`} target="_blank" rel="noreferrer">pipeline/analysis/event_study.py</a>{' '}
        and <a href={`${REPO}/blob/main/notebooks/03_event_study.ipynb`} target="_blank" rel="noreferrer">notebooks/03_event_study.ipynb</a>.
      </p>
      {outlook && <OutlookMethods outlook={outlook} meta={meta} />}
      <SimulatorMethods meta={meta} />
      <p className="methods-back">
        <a href="#">← Back to the map</a>
      </p>
    </main>
  );
}
