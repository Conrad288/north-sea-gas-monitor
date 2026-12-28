// The key-numbers strip (Phase 4.5): four tiles along the top, always visible. Each is a button that opens its
// section; its source and as-of show on hover and keyboard focus and are its accessible description. The values come
// from keyNumbers.ts (the panels' own helpers).
import {useId} from 'react';
import {Rolling} from '../Rolling';
import type {SectionId} from './route';
import type {Tile, TileId} from './tiles';

interface KeyNumbersProps {
  tiles: Tile[];
  /** The open section: its tiles are marked. */
  active: SectionId;
  onOpen: (section: SectionId) => void;
  /** Tiles the guided tour points at. */
  highlight?: readonly TileId[];
}

export function KeyNumbers({tiles, active, onOpen, highlight = []}: KeyNumbersProps) {
  return (
    <ul className="key-strip" aria-label="Key numbers">
      {tiles.map((tile) => (
        <TileItem key={tile.id} tile={tile} active={tile.section === active} highlighted={highlight.includes(tile.id)} onOpen={onOpen} />
      ))}
    </ul>
  );
}

function TileItem({tile, active, highlighted, onOpen}: {tile: Tile; active: boolean; highlighted: boolean; onOpen: (s: SectionId) => void}) {
  const asOfId = useId();
  return (
    <li className={`tile-item${highlighted ? ' tour-highlight' : ''}`}>
      <button
        type="button"
        className={`tile${active ? ' active' : ''}`}
        data-tile={tile.id}
        aria-describedby={asOfId}
        onClick={() => onOpen(tile.section)}
      >
        <span className="tile-label">{tile.label}</span>
        <span className={`tile-status status-${tile.status.replace(/\s+/g, '-')}`}>{tile.status}</span>
        <span className="tile-value">
          <span className="num"><Rolling value={tile.value} /></span> <span className="tile-unit">{tile.unit}</span>
          {tile.extra && (
            <>
              {' '}
              <span className="num tile-extra"><Rolling value={tile.extra} /></span>
            </>
          )}
        </span>
      </button>
      <span className="tile-asof" id={asOfId} role="tooltip">
        {tile.asOf}
      </span>
    </li>
  );
}
