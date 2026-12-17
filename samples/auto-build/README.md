# Automatic build sample set (synthetic)

Everything here is invented. `make_samples.py` writes every other file in this folder; run it again after changing it:

```powershell
uv run python samples/auto-build/make_samples.py
```

Drop all of them (or the scan instead of the plan PDF) on `/build`, or run `uv run sitemap build samples/auto-build/*`.
What the build should find is listed at the top of `make_samples.py`. Reading the scan needs a recorded or live
vision reading. Record one (one vision call on your key) with
`$env:OPENAI_API_KEY='sk-...'; uv run python samples/auto-build/record_scan.py`; after that it replays offline.
See README.sitemap.md, "Automatic build".
