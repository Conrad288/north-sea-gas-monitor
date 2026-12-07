# Project brief

A live, interactive model of Norway-to-Europe gas supply that turns field outages into
storage and price impact, built to start conversations in trading interviews.

**One-line pitch:** "I built a live model of Norway's gas exports to Europe. You can take any
field offline and see what happens to European storage and to TTF, based on how the
market actually reacted to past outages."

**The finding to aim for** (template, filled by whatever the data says): "An unplanned
Norwegian outage of X mcm/d has moved front-month TTF by about Y% within Z days
since December 2021, and the effect is roughly N times larger when EU storage is below its 5-year
average." A null or weak result is still a result, reported honestly.

**Audience:** gas, LNG and commodity traders and commercial analysts reading my CV; then
recruiters and classmates.

| # | Module | What the visitor sees | Why a trader cares |
|---|--------|-----------------------|--------------------|
| 1 | 3D network map | Tilted North Sea view: fields, processing plants, export pipelines with animated flow sized to current nominations | Shows I understand the physical system behind the price |
| 2 | Live outage feed | Gassco outages on the map, planned vs unplanned, lost mcm/d, start/end | Outages are the main supply-side news flow for TTF |
| 3 | Storage tracker | EU storage this year vs the 5-year min/max/average band | The chart every European gas desk checks |
| 4 | Event study | Historical price reaction to unplanned outages, with method and uncertainty | The defensible, quantitative core |
| 5 | Shock simulator | Pick a field, size, duration: see lost supply, projected storage path, estimated TTF impact with confidence band | The "wow" moment in an interview |
| 6 | LNG tanker layer (stretch) | Live LNG carriers approaching NW European terminals, plus terminal send-out | Completes the supply picture: pipeline + LNG |

## Done means

- [ ] Public URL that loads fast and works on a laptop in an interview (mobile can be simplified)
- [ ] Data refreshes on its own: outages hourly, flows/storage daily
- [ ] One quantitative finding with a methods page, robustness checks and a placebo test
- [ ] I can explain every number and design choice without notes
- [ ] README with architecture, data sources and how to run it

**Not in scope:** trading signals or price forecasts, investment advice, paid data, user
accounts, oil markets, detailed coverage of every EU country.
