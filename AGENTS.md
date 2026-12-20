# NIKKI++ release rules

- `update/update_manifest.jsonc` is a permanent compatibility file for versions 1.0.0–1.1.3. Keep it synchronized with `update_manifest.json`; never delete or rename it.
- `package_url` and `fallback_urls` are the legacy full-package route for <=1.2.3.
- Starting with 1.2.5, `wincheng` is the program package and `winshu` is the data package. Keep names unchanged.
- Personal data paths must remain protected during updates.
