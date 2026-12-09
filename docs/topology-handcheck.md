# Topology hand-check (2026-12-09)

All 107 lines of `docs/topology-review.md` (topology.csv @ `dfafafd`, 69 rows, plus 38 UMM asset aliases) were
checked against their cited sources and ticked. The check was done by Claude on Conrad's instruction, from live
sources and the committed data, as recorded below. "Checked" means the line's claim matches what the source says
today; it does not mean the source is the only possible reading.

## What each source confirmed

| Source (as read on 2026-12-09) | Lines it covers | Result |
|---|---|---|
| **Lovdata FOR-2002-12-20-1724** (Gassled tariff regulation), live page, "Sist endret FOR-2025-12-05-2450 fra 01.01.2026" | All `member_of gassled-area-d` rows; Area A (Statfjord B → Kårstø incl. Gullfaks satellite, Johan Sverdrup T-connections); Area B (Åsgard B → Kårstø incl. Njord, Skarv T-connections); Area G (Kvitebjørn → Kollsnes incl. Visund and Troll B T-connections); Area H (Norne); Area O (Aasta Hansteen → Nyhamna incl. Dvalin T-connection); § 2 Area D exits ("Europipe II grenrørledning til Danmark", Gina Krog injection tie-in) | All match. Area D lists Europipe I as "40″ … fra Draupner S stigerørsplattform, via Draupner E", Norpipe as "36″ … fra Draupner S … til terminalen i Emden, inklusive Y-forbindelse for tilknytning av Ekofisk", and the Dornum–Emden 42″ line. |
| **Sodir FactMaps layers** (cache `data/raw/sodir/`, fetched 2026-12-09 by 2.1c): pipelines, facilities, fields, TUF | Every `data` row's pipeline npdids and from/to facilities (63 claims); every node's Sodir id (41 nodes resolve to the named facility/field/pipeline); field `status` (Heimdal "Shut down", the rest "Producing") | All match. Wording nit below (Europipe I to-facility). |
| **Sodir field descriptions**, "Transport" text (official FactPages table `field_description`, CSV export) | Every `documented` row citing a Sodir field text: Oseberg, Heimdal, Gullfaks, Johan Sverdrup, Åsgard, Norne, Kristin, Njord, Skarv, Heidrun, Dvalin, Aasta Hansteen, Ormen Lange, Troll, Kvitebjørn, Visund, Sleipner Øst/Vest, Gina Krog, Gjøa, Vega, Statfjord, Martin Linge, Ekofisk, Valhall, Snøhvit | All match. Sodir's Njord text ("40-kilometre pipeline connected to the Åsgard Transport System") independently confirms the 2.1b Njord fix. |
| **Gassco**: Europipe page; "Pipelines and platforms" (the `where-we-are` URL now redirects there) | Europipe I Draupner E → Dornum, 42″ Dornum → "metering station at Emden", 48 km; Europipe II Kårstø → Dornum; Gjøa gas pipe → FLAGS; Tampen link Statfjord → FLAGS; Polarled Aasta Hansteen → Nyhamna; Vesterled OGT/Statpipe → St. Fergus | All match. |
| **Gassco, "Det norske gasstransportsystemet 2024"** (PDF, capacity table, MSm3/d) | 2.1c rows and Draupner hub notes: Kårstø–Draupner S 12.0, Sleipner–Draupner S 55.0, Heimdal bypass–Draupner S 35.0, Draupner S–Ekofisk 32.4, Kollsnes–Draupner E 80.0, Europipe 48.0, Franpipe 54.2 | All match. |
| **Norsk Oljemuseum, "Statpipe"** | Draupner hub quote (Kårstø → Dunkerque row and the 2.1c Dunkerque rows) | Quote matches the page text as indexed by search, but **the URL `https://norskolje.museum.no/statpipe-1` returns 404 today** (see follow-ups). |
| **Committed UMM history** `data/history/acer_gassco_umm_messages.csv` | UMM-based aliases and notes: "Hammerfest" (3 messages, Gas treatment plant unavailability, 18.4 mcm/d, same as Hammerfest LNG – Melkoeya); "Troll to Area G" (technical capacity 6.0); "Fields Delivering into SEGAL" (254 messages; remarks "Process problems at Gjoea/Vega" ×9, "Compressor trip at Gjoea field"); "Gina Krog Import" (75 messages); "Sleipner" (206 messages) | All match. |

The three `inferred` lines (Sleipner group = Sleipner Øst + Vest; Statfjord in "Fields Delivering into SEGAL";
alias "Hammerfest") were checked against the evidence above and accepted as inferences; they stay labelled `inferred`.

## Wording follow-ups (content is right; fix the citations next time topology.csv is touched)
1. **Europipe I rows** (e.g. kollsnes → emden via Europipe I): the source text reads "Sodir pipelines 326340, 327394:
   DRAUPNER E -> EUROPIPE-SCP -> landfall at Dornum". Sodir's to-facility for 327394 is **EMDEN**; "lands at Dornum"
   is Gassco's wording. Suggested: "… -> EUROPIPE-SCP -> EMDEN (Sodir to-facility; Gassco: lands at Dornum, 42″ on to
   the Emden metering station)".
2. **Gjøa / Vega member rows**: "UMM reason … 'Process problems at Gjoea/Vega'" is in the UMM **remarks** column, not
   the reason column (reason = "Process problems").
3. **Norsk Oljemuseum URL** is dead (404). Replace or back up with Havtil, "The network beneath the waves" (2026):
   "Draupner is a hub in the pipeline network and has the function of mixing sales gas from various sources", or keep
   the Gassco 2024 capacity table as the primary source for the Draupner rows.
4. **Gassco `where-we-are` URL** redirects to `/en/about-us/where-we-are/pipelines-and-platforms/`; update when convenient.
5. Heimdal → St Fergus: Sodir's Heimdal text says the Heimdal line joined the Frigg line "to the SEGAL terminal",
   while Lovdata puts the 32″ Heimdal → St. Fergus line (Vesterled) in Gassled Area D. Same landing point (st-fergus),
   no change to the model; worth knowing if asked.

## For interviews: the five lines worth opening yourself
1. Lovdata Area D: Europipe I starts at Draupner S "via Draupner E" (why every Draupner S stream can reach Emden and
   Dunkerque).
2. Gassco 2024 capacity table: 102 in / 32.4 out of Draupner S towards Norpipe.
3. Gassco Europipe page: Dornum landfall, 48 km on to the Emden metering station (why Europipe I counts at Emden).
4. Sodir Njord text: Njord gas goes via Åsgard Transport (the 2.1b correction).
5. Sodir Statfjord text: since 2007 gas goes via Tampen Link and FLAGS to the UK (why it sits under St Fergus but is
   outside Gassled).
