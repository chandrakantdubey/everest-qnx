# DepotReady Dispatcher View (`console/`)

Static, dependency-free web console that replays `tools/refsim --timeline` outputs for scenarios **S2-A** and **S2-B** across **FCFS**, **EDF**, **EVerest even-split**, and **DepotReady**.

## Open locally

Either open directly from the filesystem (`file://`):

```bash
xdg-open console/index.html
```

Or serve over HTTP:

```bash
python3 -m http.server 8080 --directory console
```

Then open `http://127.0.0.1:8080/`. Optional query parameters select the initial view (`?scenario=S2-A&policy=depot_ready&t=07:00`). You can also load any custom `python3 -m tools.refsim --timeline` JSON export via **Load JSON**.

## Regenerating `console/data/`

All scenario numbers in `console/data/` are generated directly by `tools/refsim` (never hand-edited):

```bash
python3 -m tools.refsim \
  --scenario tools/refsim/scenarios/s2a.json \
  --policy fcfs --policy edf --policy even_split --policy depot_ready \
  --timeline > console/data/s2a.json

python3 -m tools.refsim \
  --scenario tools/refsim/scenarios/s2b.json \
  --policy fcfs --policy edf --policy even_split --policy depot_ready \
  --timeline > console/data/s2b.json

python3 -c '
import json
from pathlib import Path
s2a = json.loads(Path("console/data/s2a.json").read_text())[0]
s2b = json.loads(Path("console/data/s2b.json").read_text())[0]
Path("console/data/scenarios.js").write_text(
    "// Auto-generated from tools/refsim --timeline output; do not edit manually.\n"
    "window.REFSIM_SCENARIOS = " + json.dumps({"S2-A": s2a, "S2-B": s2b}) + ";\n",
    encoding="utf-8",
)
'
```
