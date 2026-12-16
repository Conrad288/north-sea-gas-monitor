# Domain primer

Norway is Europe's largest pipeline gas supplier, so outages on the Norwegian shelf are
one of the main supply-side drivers of TTF, Europe's benchmark gas price. Items marked
**verify** are from memory and must be checked against Gassco or Sodir data while building.

## The physical system

- Gassco runs the Norwegian gas transport system: more than 8,800 km of high-pressure
  pipelines, processing plants and receiving terminals (Gassco principles).
- Gas takes 3–7 days to travel from field to delivery point, depending on flow rate and
  field location (same source). The simulator should respect this lag.
- Normal export level: before the autumn 2024 maintenance season, pipeline supply ran
  mostly at 325–350 mcm/d (MNI, Sept 2024).
- Troll is the largest gas field, about 129 mcm/d of capacity. In late 2025, Gassco's
  schedule had Troll offline 2–18 September 2027, the heaviest maintenance month
  since September 2024 (Argus,
  https://www.argusmedia.com/en/news-and-insights/latest-market-news/2748681-norwegian-september-2027-gas-works-set-to-be-heavy;
  dates re-checked 2026-12-16). Gassco revises these schedules.
- Processing plants (**verify**): Kollsnes near Bergen (Troll, plus Kvitebjørn and Visund),
  Kårstø north of Stavanger, Nyhamna (Ormen Lange, and Aasta Hansteen via Polarled).
  Hammerfest LNG (Snøhvit) exports LNG by ship, not by pipeline.
- Export pipelines and landing points (**verify**): Europipe I/II and Norpipe to Germany
  (Dornum, Emden), Zeepipe to Belgium (Zeebrugge), Franpipe to France (Dunkirk),
  Langeled to the UK (Easington), Vesterled to the UK (St Fergus), Baltic Pipe to Poland
  via Denmark.
- Mapping field → processing plant → pipeline → landing point is a core project task. It
  lives in `pipeline/config/topology.csv`.

## Market information

- **UMMs (Urgent Market Messages):** EU market-abuse rules (REMIT) require operators
  to publish inside information such as outages. Gassco publishes planned and
  unplanned events with their volume impact on umm.gassco.no.
- **Planned vs unplanned:** planned maintenance is known weeks or months ahead and is
  mostly priced in already. Unplanned outages are the surprises, so the event study
  uses those.
- **TTF** (Title Transfer Facility, Netherlands) is the European benchmark hub. Futures
  trade on ICE Endex in EUR/MWh. **NBP** is the UK hub (pence/therm).
- **Storage:** EU storage acts as the buffer between summer injection and winter
  withdrawal. The market watches % full against the 5-year range. The EU filling target
  was historically 90% by 1 November and was made more flexible in 2025 (**verify**
  current rules).
- **Other price drivers** (controls or context): LNG arrivals and competition with Asia
  (JKM), temperature/heating demand, wind output (gas-for-power), carbon price
  (EUAs), coal-to-gas switching, oil prices.

## Units and conventions

| Quantity | Unit used on the site | Notes |
|----------|-----------------------|-------|
| Pipeline flow | mcm/d | ENTSOG reports energy (kWh/d); convert using the calorific value the source gives, roughly 10.5–11 GWh per mcm. Never hardcode one factor without noting it. |
| Storage | TWh and % full | As reported by GIE AGSI+ |
| Price | EUR/MWh | Front-month TTF settlement |
| Time | UTC in data, CET on screen | Gas day runs 06:00–06:00 CET |
