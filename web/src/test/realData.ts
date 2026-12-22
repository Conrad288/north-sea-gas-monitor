// The live files in data/public/, for the few tests that must hold for the REAL data, not only for fixtures:
// every outage has a place on the map, and the final trunks are the ones docs/design.md names. Read-only.
// If the pipeline changes these files in a way that breaks a rule, the test fails before the site does.
import {readFileSync} from 'node:fs';
import type {
  EventStudyFile,
  FlowsFile,
  MetaFile,
  NetworkFile,
  NominationsFile,
  OutagesFile,
  PriceOutlookFile,
  PricesFile,
  SimulatorParamsFile,
  StorageFile,
} from '../types/contracts';

const read = <T>(name: string): T => JSON.parse(readFileSync(new URL(`../../../data/public/${name}`, import.meta.url), 'utf8')) as T;

export const realNetwork = (): NetworkFile => read<NetworkFile>('network.geojson');
export const realOutages = (): OutagesFile => read<OutagesFile>('outages.json');
export const realFlows = (): FlowsFile => read<FlowsFile>('flows.json');
export const realNominations = (): NominationsFile => read<NominationsFile>('nominations.json');
export const realEventStudy = (): EventStudyFile => read<EventStudyFile>('event_study.json');
export const realMeta = (): MetaFile => read<MetaFile>('meta.json');
export const realPrices = (): PricesFile => read<PricesFile>('prices.json');
export const realPriceOutlook = (): PriceOutlookFile => read<PriceOutlookFile>('price_outlook.json');
export const realStorage = (): StorageFile => read<StorageFile>('storage.json');
export const realSimulatorParams = (): SimulatorParamsFile => read<SimulatorParamsFile>('simulator_params.json');
