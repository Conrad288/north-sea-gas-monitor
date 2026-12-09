import {describe, expect, it} from 'vitest';
import {headlineContent} from './headlineText';
import {flows, nominations} from '../test/fixtures';

describe('headlineContent', () => {
  const content = headlineContent(nominations, flows);

  it("leads with Gassco's NCS sum for today, its gas day and the update time in Oslo", () => {
    expect(content.today).toBe('125.3'); // ncs_total_mcmd, not the six-point 110.1
    // updated_at 15:13:10 UTC = 16:13 in Oslo in December (CET, UTC+1).
    expect(content.context).toBe('Gassco nominations, gas day 2026-12-09, updated 16:13 Oslo');
  });

  it('gives the measured ENTSOG total with its own gas day on the line below', () => {
    expect(content.measured).toBe('Measured (ENTSOG): 67.4 mcm/d on gas day 2026-12-07');
  });

  it('defines nominations and gives the like-for-like six-point figure for today', () => {
    expect(content.definition).toMatch(/^Nominations: the gas shippers have scheduled/);
    expect(content.definition).toContain('06:00 to 06:00 CET');
    expect(content.definition).toContain('St Fergus, SEGAL and "other" included');
    expect(content.definition).toContain('the same six points are nominated at 110.1 mcm/d today');
  });

  it('follows summer time: 15:13 UTC in July is 17:13 in Oslo', () => {
    const summer = headlineContent({...nominations, gas_day: '2027-07-01', updated_at: '2027-07-01T15:13:10Z'}, flows);
    expect(summer.context).toBe('Gassco nominations, gas day 2027-07-01, updated 17:13 Oslo');
  });
});
