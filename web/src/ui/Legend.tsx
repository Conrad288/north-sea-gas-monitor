// The legend: four plain lines, one per thing a first-time reader needs to read the map. The finer points (dashed =
// drawn, not surveyed; routes outside Gassled; what the particles mean) are in the tooltips and the methods
// (docs/design.md, "Legend").

/** Shown while the simulator is open (simOverlay.ts): each style has its own dash or shape as well as its colour. */
function SimulationKey() {
  return (
    <>
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><line className="lg-sim cut" x1="1" y1="6" x2="15" y2="6" /></svg>
        Red, dashed: the asset taken offline; red ring: gas lost
      </div>
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><line className="lg-sim gained" x1="1" y1="6" x2="15" y2="6" /></svg>
        White: rerouted or extra gas, up to
      </div>
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><line className="lg-sim bottleneck" x1="1" y1="6" x2="15" y2="6" /></svg>
        Yellow, dotted: where more gas cannot get through
      </div>
    </>
  );
}

export function Legend({simulating = false}: {simulating?: boolean}) {
  return (
    <section className="legend" aria-label="Map legend">
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><line className="lg-line trunk" x1="1" y1="6" x2="15" y2="6" /></svg>
        Bright lines: main export pipelines
      </div>
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><line className="lg-line feeder" x1="1" y1="6" x2="15" y2="6" /></svg>
        Faint lines: field pipelines
      </div>
      <div>
        <svg viewBox="0 0 16 12" aria-hidden="true"><circle className="lg-dot" cx="8" cy="6" r="4.5" /></svg>
        Dot size: gas flowing in today
      </div>
      {/* While simulating, the live outage rings are hidden: the simulation's key takes their place. */}
      {simulating ? (
        <SimulationKey />
      ) : (
        <div>
          <svg viewBox="0 0 16 12" aria-hidden="true">
            <circle className="lg-ring planned" cx="5" cy="6" r="3.5" />
            <circle className="lg-ring unplanned" cx="11" cy="6" r="4.5" />
          </svg>
          Orange ring: capacity offline (bigger = more; thick = unplanned)
        </div>
      )}
    </section>
  );
}
