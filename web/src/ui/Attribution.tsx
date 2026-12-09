// Credits shown with the map. Sodir's licence (NLOD 2.0) requires its credit wherever the network is shown; the
// text comes from meta.json, so the pipeline that writes the network also writes the credit it needs. GIE's credit
// is on the storage panel itself (Panels.tsx), next to its data.
import type {MetaFile} from '../types/contracts';

export function Attribution({meta}: {meta: MetaFile}) {
  const network = meta.datasets.network;
  return (
    <footer className="attribution">
      {network?.credit && <p>{network.credit}</p>}
      <p>
        Land: <a href="https://www.naturalearthdata.com" target="_blank" rel="noreferrer">Natural Earth</a>
        {' · '}Flows: ENTSOG{' · '}Storage: GIE AGSI+{' · '}Outages: Gassco UMM / ACER REMIT
      </p>
    </footer>
  );
}
