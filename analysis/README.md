# Analysis

Research on the warehouse's marts. Each folder is one article: a notebook that reads the dbt
models read-only, plus the SQL it uses.

| Article | Question | Read |
|---|---|---|
| [`sleepers/`](sleepers/) | Can you spot a sleeper before it breaks out? | [notebook](sleepers/sleepers.ipynb) · [HTML](../docs/sleepers/index.html) |

## Running a notebook

```bash
pip install -r requirements-analysis.txt
cd analysis/sleepers
python -m nbconvert --to notebook --execute --inplace sleepers.ipynb          # rerun on the current warehouse
python -m nbconvert --to html --no-input --output-dir ../../docs/sleepers --output index sleepers.ipynb   # the article page
```

The notebook reads `DOWSING_DB_PATH` (default: the warehouse in the repo root), read-only, so it
can run while the app is open. Rerun it after a new month is loaded and every number in the text
updates: the prose that quotes numbers is generated from the data.
