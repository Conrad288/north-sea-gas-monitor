// What shows while the data files load: the page's own layout with grey bars for its text and charts, so nothing jumps
// when the content fades in over it (Phase 4.8). It uses the real layout's classes, and each bar is an invisible run of
// characters in the real type size, so the two stay the same size when the styles change.
import type {ViewMode} from './viewMode';
import type {SectionId} from './nav/route';

const TILES = 4;

/** A grey bar as long as `length` characters of the text around it. */
const Bone = ({length}: {length: number}) => <span className="bone">{'\u00a0'.repeat(length)}</span>;

/** Each panel of a section: lines of text (in characters), with or without a chart, then rows of a list. */
interface PanelShape {
  lines: readonly number[];
  chart: boolean;
  rows: number;
}

const SHAPES: Record<SectionId, readonly PanelShape[]> = {
  today: [
    {lines: [38, 24], chart: true, rows: 0},
    {lines: [38, 12], chart: false, rows: 5},
  ],
  storage: [{lines: [38, 30], chart: true, rows: 0}],
  price: [
    {lines: [38, 30], chart: true, rows: 0},
    {lines: [38, 34], chart: true, rows: 2},
  ],
  simulate: [{lines: [38, 20], chart: false, rows: 6}],
  about: [{lines: [38, 38, 20], chart: false, rows: 3}],
};

/** A panel's inside: also used while the simulator's own file loads. */
export const BodySkeleton = ({lines, chart, rows}: PanelShape) => (
  <div className="skeleton-body" aria-hidden="true">
    {lines.map((length, i) => (
      <p className="panel-lead" key={i}><Bone length={length} /></p>
    ))}
    {chart && <div className="bone bone-chart" />}
    {Array.from({length: rows}, (_, i) => (
      <p className="skeleton-row" key={i}><Bone length={18 - (i % 3) * 3} /><Bone length={6} /></p>
    ))}
  </div>
);
export const SIMULATOR_SHAPE = SHAPES.simulate[0]!;

const PanelSkeleton = (shape: PanelShape) => (
  <div className="panel">
    <p className="skeleton-row"><Bone length={16} /><Bone length={10} /></p>
    <BodySkeleton {...shape} />
    <p className="panel-source"><Bone length={40} /></p>
  </div>
);

/** The whole page, or `section` null for the methods page. `leaving`: the content is there, fade out over it. */
export function SiteSkeleton({section, mode, leaving}: {section: SectionId | null; mode: ViewMode; leaving: boolean}) {
  return (
    <div className={`skeleton${leaving ? ' leaving' : ''}`}>
      {!leaving && <p className="visually-hidden" role="status">Loading the network…</p>}
      {section === null ? (
        <div className="methods" aria-hidden="true">
          {[24, 60, 70, 66, 40].map((length, i) => <p key={i}><Bone length={length} /></p>)}
        </div>
      ) : (
        <div className={`site mode-${mode}`} aria-hidden="true">
          <div className="topbar">
            <div className="key-strip">
              {Array.from({length: TILES}, (_, i) => (
                <div className="tile-item" key={i}>
                  <div className="tile">
                    <span className="tile-label"><Bone length={12} /></span>
                    <span className="tile-status"><Bone length={6} /></span>
                    <span className="tile-value"><span className="num"><Bone length={5} /></span></span>
                  </div>
                </div>
              ))}
            </div>
            <div className="toolbar"><span className="toolbar-button"><Bone length={36} /></span></div>
          </div>
          <div className="skeleton-main">
            <div className="overlay-left headline"><p className="skeleton-headline"><Bone length={26} /></p></div>
            <div className="side sheet-peek">
              <div className="tabs"><span className="tab"><Bone length={40} /></span></div>
              <div className="tabpanel">{SHAPES[section].map((shape, i) => <PanelSkeleton key={i} {...shape} />)}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
