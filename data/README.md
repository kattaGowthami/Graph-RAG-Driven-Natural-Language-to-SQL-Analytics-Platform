# data/

Synthetic supply chain CSVs (git-ignored). Regenerate them with:

```bash
cd backend && uv run python scripts/generate_data.py   # fixed seed, so the output is always identical
```

Then load them into Postgres with `uv run python scripts/load_domain_data.py`.
