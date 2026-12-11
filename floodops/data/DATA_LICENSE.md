# Data licence and attribution

The files in `data/raw/` named `osm_*.json` and the derived data built from them
contain data from **OpenStreetMap**, © OpenStreetMap contributors, available under
the **Open Database Licence (ODbL) 1.0**: https://www.openstreetmap.org/copyright

What this means for this repository:

- **Attribution** "© OpenStreetMap contributors" must accompany any use or
  publication of this data, including maps, slides and demo screenshots.
- **Share-alike** If this repository is published, the `data/` folder and any database
  derived from it (for example the road graph or facility list, including attributes we
  add such as simulated capacities) is offered under ODbL.
- **Code** is separate from the database and is not covered by ODbL.
- Coordinates in this database come from OpenStreetMap only. Do not copy data from
  other map vendors into this folder.
- Simulated attributes (capacities, resources, failures, demand) are not OpenStreetMap
  data; they are labelled SIMULATED or PROVISIONAL in `data/manifest.json`.

`data/manifest.json` records each source, its checksum, retrieval date, licence and
status. This is a project note, not legal advice.
