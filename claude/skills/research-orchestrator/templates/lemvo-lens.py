#!/usr/bin/env python3
"""Lemvo Lens — literature search and mechanism cards."""
from pathlib import Path
import runpy


def main(argv=None):
    # Keep the same client, cache, ledger and CLI options as existing projects.
    client = runpy.run_path(str(Path(__file__).with_name('insightpro-client.py')))
    return client['main'](argv)


if __name__ == '__main__':
    raise SystemExit(main())
