// The tiny legend: one line per visual rule on the map, each with a small sample drawn like the map draws it.

/** `particles`: false on a phone and under reduced motion, where none are drawn, so the line is left out. */
export function Legend({particles}: {particles: boolean}) {
  return (
    <section className="legend" aria-label="Legend">
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><circle className="lg-dot" cx="8" cy="6" r="4.5" /></svg>
        dot size = landing-point flow
      </div>
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true">
          <circle className="lg-ring planned" cx="5" cy="6" r="3.5" />
          <circle className="lg-ring unplanned" cx="11" cy="6" r="4.5" />
        </svg>
        ring size = unavailable mcm/d (planned dim, unplanned bright)
      </div>
      {particles && (
        <div>
          <svg viewBox="0 0 16 12" aria-hidden="true"><line className="lg-particle" x1="2" y1="6" x2="14" y2="6" /></svg>
          particle density on final trunks = landing-point flow; elsewhere direction only
        </div>
      )}
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><line className="lg-line dashed" x1="1" y1="6" x2="15" y2="6" /></svg>
        dashed = drawn, not surveyed
      </div>
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><line className="lg-line dim" x1="1" y1="6" x2="15" y2="6" /></svg>
        dim lines = outside Gassled
      </div>
    </section>
  );
}
