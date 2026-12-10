// A five-node network for the simulator's tests, small enough to check by hand. Everything else in the file
// (baseline, price, conversion, assumptions) is the real simulator_params.json.
//
//   field f (30) --inlet--> plant p (50) --pipe a (40)--> landing point e1 (40)
//                                        --pipe b (20)--> landing point e2 (30)
//   field g (10) ---------------------------pipe c (?)--> landing point e2
//
// Nominations: e1 25, e2 15 (e1 is in the UK, e2 in the EU). Only f and p reach e1, so both are its sole supply.
import type {SimAsset, SimEdge, SimNode, SimulatorParamsFile} from '../types/contracts';
import {realSimulatorParams} from './realData';

const node = (id: string, kind: SimNode['kind'], capacity: number | null, sole: string[] = []): SimNode => ({
  id, name: id.toUpperCase(), kind, capacity_mcmd: capacity, capacity_id: capacity === null ? null : id, on_map: true,
  sole_supply_of: sole, note: null,
});

const edge = (id: string, kind: SimEdge['kind'], from: string, to: string, asset: string | null, capacity: number | null,
  sole: string[] = []): SimEdge => ({
  id, kind, from_node: from, to_node: to, asset_id: asset, capacity_mcmd: capacity, capacity_id: capacity === null ? null : id,
  sole_supply_of: sole,
});

const asset = (id: string, kind: SimAsset['kind'], capacity: number | null, nodes: string[], edges: string[], reaches: string[],
  sole: string[]): SimAsset => ({
  id, name: id.toUpperCase(), kind, modelled: true, reason: null, nodes, edges, capacity_mcmd: capacity,
  capacity_text: capacity === null ? null : `${capacity} mcm/d`, capacity_ids: [], reaches, sole_supply_of: sole,
  can_uprate: kind === 'field' || kind === 'plant' || kind === 'group',
});

export function tinyParams(nominations: {e1: number; e2: number} = {e1: 25, e2: 15}): SimulatorParamsFile {
  const real = realSimulatorParams();
  return {
    ...real,
    nodes: [
      node('f', 'field', 30, ['e1']), node('g', 'field', 10), node('p', 'plant', 50, ['e1']),
      node('e1', 'landing_point', 40, ['e1']), node('e2', 'landing_point', 30, ['e2']),
    ],
    edges: [
      edge('inlet:f>p', 'inlet', 'f', 'p', null, null, ['e1']),
      edge('a:p>e1', 'pipeline', 'p', 'e1', 'a', 40, ['e1']),
      edge('b:p>e2', 'pipeline', 'p', 'e2', 'b', 20),
      edge('c:g>e2', 'pipeline', 'g', 'e2', 'c', null),
    ],
    exits: [
      {id: 'e1', name: 'E1', country: 'GB', eu: false, nomination_mcmd: nominations.e1},
      {id: 'e2', name: 'E2', country: 'DE', eu: true, nomination_mcmd: nominations.e2},
    ],
    assets: [
      asset('f', 'field', 30, ['f'], [], ['e1', 'e2'], ['e1']),
      asset('g', 'field', 10, ['g'], [], ['e2'], []),
      asset('p', 'plant', 50, ['p'], [], ['e1', 'e2'], ['e1']),
      asset('a', 'pipeline', 40, [], ['a:p>e1'], ['e1'], ['e1']),
      asset('b', 'pipeline', 20, [], ['b:p>e2'], ['e2'], []),
      asset('c', 'pipeline', null, [], ['c:g>e2'], ['e2'], []),
      asset('e1', 'landing_point', 40, ['e1'], [], ['e1'], ['e1']),
      asset('e2', 'landing_point', 30, ['e2'], [], ['e2'], ['e2']),
      {...asset('x', 'hub', null, [], [], [], []), modelled: false, reason: 'No published capacity.'},
    ],
  };
}
