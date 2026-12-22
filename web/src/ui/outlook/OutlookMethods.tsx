// "Price outlook" on the methods page, generated from price_outlook.json: the frozen specification, the backtest,
// the challenger and what the outlook does not claim. No number is typed here, so the page follows the daily job.
import type {MetaFile, PriceOutlookFile} from '../../types/contracts';
import {formatDay} from '../../format';
import {HORIZON_NAMES, leadSentence, pText, share, titleParts, volatilityText} from './outlook';

const REPO = 'https://github.com/Conrad288/north-sea-gas-monitor';

export function OutlookMethods({outlook, meta}: {outlook: PriceOutlookFile; meta: MetaFile}) {
  const {backtest, challenger, contract} = outlook;
  const entry = meta.datasets.price_outlook;
  // In a new year the 1-week rows have origins before the to-expiry rows do: every year of any row, gaps shown as "–".
  const years = [...new Set(backtest.rows.flatMap((r) => r.by_year.map((y) => y.year)))].sort();
  const rejected = backtest.rows.filter((r) => !r.passes);
  return (
    <section aria-labelledby="outlook-methods">
      <h2 id="outlook-methods">Price outlook</h2>
      <p>
        <strong>{titleParts(outlook)[1].replace(/^./, (c) => c.toUpperCase())}.</strong> {leadSentence(outlook, false)}
      </p>
      <p>
        <strong>Written down before any number.</strong> The method, the backtest and the challenger&apos;s rule were frozen on{' '}
        <span className="num">{outlook.frozen_on}</span>, in{' '}
        <a href={`${REPO}/commit/${outlook.frozen_spec_commit}`} target="_blank" rel="noreferrer">
          commit <span className="num">{outlook.frozen_spec_commit.slice(0, 7)}</span>
        </a>
        . In brief:
      </p>
      <ul className="methods-spec">
        {outlook.spec.map((line) => <li key={line}>{line}</li>)}
      </ul>
      <p>
        Today: the {contract.label} contract, <span className="num">{contract.trading_days_left}</span> trading days before its expected last
        one ({formatDay(contract.expected_last_trading_day)}). {volatilityText(outlook)}
      </p>

      <h3>Does the range hold as often as it says?</h3>
      <p>
        Every trading day from <span className="num">{backtest.first_origin}</span> to <span className="num">{backtest.last_origin}</span> is a
        starting point, using only what was known that day (<span className="num">{backtest.n_without_history}</span> earlier days had too
        little history). &quot;Held&quot; is the share of ranges the later close fell inside. The Kupiec test asks whether that share fits
        the stated one, on windows that do not overlap; a p-value below 0.05 says it does not.{' '}
        {rejected.length === 0
          ? 'None of the six ranges is rejected, which is not proof that they are right: the to-expiry test has few independent cases.'
          : `Rejected: ${rejected.map((r) => `${HORIZON_NAMES[r.horizon]} ${r.level}%`).join(', ')}.`}
      </p>
      <div className="table-scroll">
        <table className="methods-table outlook-backtest">
          <caption>Backtest: share of ranges that held, all starting days and by year</caption>
          <thead>
            <tr>
              <th scope="col">Range</th>
              <th scope="col">Held</th>
              <th scope="col">n</th>
              <th scope="col">Kupiec p (n)</th>
              <th scope="col">Mean width, EUR/MWh</th>
              {years.map((year) => <th key={year} scope="col">{year}</th>)}
            </tr>
          </thead>
          <tbody>
            {backtest.rows.map((r) => (
              <tr key={`${r.horizon}-${r.level}`}>
                <th scope="row">{HORIZON_NAMES[r.horizon]}, {r.level}%</th>
                <td className="num">{share(r.coverage)}</td>
                <td className="num">{r.n.toLocaleString('en-GB')}</td>
                <td className="num">{pText(r.kupiec_p)} ({r.n_test})</td>
                <td className="num">{r.mean_width.toFixed(2)}</td>
                {years.map((year) => {
                  const y = r.by_year.find((b) => b.year === year);
                  return <td key={year} className="num">{y ? share(y.coverage) : '–'}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3>Does storage add anything?</h3>
      <p>{challenger.rule}</p>
      <div className="table-scroll">
        <table className="methods-table outlook-challenger">
          <caption>Storage model against &quot;the price stays where it is&quot;, out of sample</caption>
          <thead>
            <tr>
              <th scope="col">Horizon</th>
              <th scope="col">n</th>
              <th scope="col">Squared error, storage model (%²)</th>
              <th scope="col">Squared error, random walk (%²)</th>
              <th scope="col">Ratio</th>
              <th scope="col">Diebold-Mariano</th>
              <th scope="col">p</th>
            </tr>
          </thead>
          <tbody>
            {challenger.rows.map((r) => (
              <tr key={r.horizon}>
                <th scope="row">{HORIZON_NAMES[r.horizon]}</th>
                <td className="num">{r.n.toLocaleString('en-GB')}</td>
                <td className="num">{r.mse_challenger.toFixed(1)}</td>
                <td className="num">{r.mse_random_walk.toFixed(1)}</td>
                <td className="num">{r.ratio.toFixed(2)}</td>
                <td className="num">{r.dm_stat.toFixed(2)}</td>
                <td className="num">{pText(r.dm_p)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>A ratio above 1 and a positive Diebold-Mariano statistic mean the storage model did worse. {challenger.verdict}</p>

      <h3>What it doesn&apos;t claim</h3>
      <ul>
        {outlook.not_claimed.map((line) => <li key={line}>{line}</li>)}
      </ul>
      <p>{outlook.forward_curve_reason}</p>
      <p className="methods-credit">{entry?.credit}</p>
      <p>
        Full specification, results and deviations:{' '}
        <a href={`${REPO}/blob/main/docs/analysis.md`} target="_blank" rel="noreferrer">docs/analysis.md</a>. Code:{' '}
        <a href={`${REPO}/blob/main/pipeline/analysis/price_outlook.py`} target="_blank" rel="noreferrer">pipeline/analysis/price_outlook.py</a>.
      </p>
    </section>
  );
}
