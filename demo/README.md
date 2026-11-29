# CLI Demo Guide

Run the live token-by-token streaming CLI demo from the repository root:

```bash
PYTHONPATH=src /opt/homebrew/bin/python3.12 -m st_bic.cli demo
```

To stream a custom query with an optional expected target SKU:

```bash
PYTHONPATH=src /opt/homebrew/bin/python3.12 -m st_bic.cli demo \
  --query "black running shoes no wait white running shoes size nine under 2000 from nike" \
  --target-sku SHO-005
```
