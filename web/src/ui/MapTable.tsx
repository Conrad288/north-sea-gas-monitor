// What the map shows, for screen readers and as a table. MapSummaryText: a visually hidden summary next to the map,
// read by screen readers. MapTable: the same data as two tables, behind the "View as table" button.
import {useRef} from 'react';
import type {MapSummary} from './mapSummary';
import {formatMcmd} from '../format';

export function MapSummaryText({summary}: {summary: MapSummary}) {
  return (
    <div className="visually-hidden" id="map-summary">
      <h2>What the map shows</h2>
      {summary.sentences.map((sentence) => (
        <p key={sentence}>{sentence}</p>
      ))}
    </div>
  );
}

const mcmd = (value: number | null) => (value === null ? '–' : formatMcmd(value));

export function MapTable({summary}: {summary: MapSummary}) {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button type="button" className="corner-button" onClick={() => dialog.current?.showModal()}>
        View as table
      </button>
      <dialog ref={dialog} className="dialog map-table" aria-labelledby="map-table-title">
        <h2 id="map-table-title">The map as a table</h2>
        <table>
          <caption>Landing points, mcm/d. Nominated: Gassco, gas day {summary.gasDay}. Measured: ENTSOG.</caption>
          <thead>
            <tr>
              <th scope="col">Landing point</th>
              <th scope="col">Country</th>
              <th scope="col">Nominated today</th>
              <th scope="col">Measured</th>
              <th scope="col">Measured on gas day</th>
            </tr>
          </thead>
          <tbody>
            {summary.landing.map((row) => (
              <tr key={row.id}>
                <th scope="row">{row.name}</th>
                <td>{row.country}</td>
                <td className="num">{mcmd(row.today)}</td>
                <td className="num">
                  {mcmd(row.measured)}
                  {row.provisional && <span className="provisional"> provisional</span>}
                </td>
                <td className="num">{row.measuredGasDay}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {summary.landing
          .filter((row) => row.note)
          .map((row) => (
            <p key={row.id} className="dialog-note">
              {row.name}, measured: {row.note}
            </p>
          ))}
        <table>
          <caption>Outages in force: Gassco UMM</caption>
          <thead>
            <tr>
              <th scope="col">Asset</th>
              <th scope="col">Type</th>
              <th scope="col">Offline, mcm/d</th>
              <th scope="col">From</th>
              <th scope="col">Until</th>
            </tr>
          </thead>
          <tbody>
            {summary.outages.length ? (
              summary.outages.map((row) => (
                <tr key={row.id}>
                  <th scope="row">{row.name}</th>
                  <td>{row.type}</td>
                  <td className="num">{formatMcmd(row.volume)}</td>
                  <td className="num">{row.start}</td>
                  <td className="num">{row.end}</td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={5}>None in force.</td>
              </tr>
            )}
          </tbody>
        </table>
        <form method="dialog">
          <button type="submit" className="dialog-close">Close</button>
        </form>
      </dialog>
    </>
  );
}
