# Independent Run Verifier (`tools/verify`)

Python 3 standard-library-only verifier for recorded EVerest MQTT telemetry and logs, implementing [`docs/verifier-spec.md`](../../docs/verifier-spec.md) with exact `int` / `fractions.Fraction` arithmetic.

## Usage

```bash
python3 -m tools.verify \
  --spec tools/verify/fixtures/pos_s2a/spec.json \
  --mqtt tools/verify/fixtures/pos_s2a/mqtt.jsonl \
  --log tools/verify/fixtures/pos_s2a/everest.log

# JSON output (exit 0 on PASS, 1 on FAIL, 2 on bad input)
python3 -m tools.verify \
  --spec tools/verify/fixtures/neg_site_limit/spec.json \
  --mqtt tools/verify/fixtures/neg_site_limit/mqtt.jsonl \
  --log tools/verify/fixtures/neg_site_limit/everest.log \
  --json

# Run tests
python3 -m unittest discover -s tools/verify/tests -v
```
