# Analysis

Research on the warehouse's marts. Each folder is one article: a notebook that reads the dbt
models read-only, plus any SQL files it uses.

| Article | Question | Read |
|---|---|---|
| [`gen3/`](gen3/) | Do top players set the meta? | [notebook](gen3/gen3.ipynb) · [HTML](../docs/gen3/index.html) |
| [`good_pokemon/`](good_pokemon/) | What makes a Pokémon good? | [notebook](good_pokemon/good_pokemon.ipynb) · [HTML](../docs/good-pokemon/index.html) |

## Running a notebook

```bash
pip install -r requirements-analysis.txt
cd analysis/gen3
python -m nbconvert --to notebook --execute --inplace gen3.ipynb          # rerun on the current warehouse
python -m nbconvert --to html --no-input --output-dir ../../docs/gen3 --output index gen3.ipynb   # the article page

# good_pokemon works the same way (about 90 seconds), with --output-dir ../../docs/good-pokemon
```

Each notebook reads `DOWSING_DB_PATH` (default: the warehouse in the repo root), read-only, so it
can run while the app is open. Most numbers in the text are generated from the data, but the article
covers a fixed period (each ends in November 2026): to extend it, change the dates in the notebook and reread the
conclusions.
