#!/usr/bin/env python3
"""Lemvo Peers — accepted-paper search and optional manuscript comparison."""
from pathlib import Path
import runpy
import shutil
import subprocess
import sys


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != 'evaluate':
        catalog = runpy.run_path(str(Path(__file__).with_name('peer-catalog.py')))
        return catalog['main'](args)

    # Only this explicit command may invoke a separate manuscript reviewer.
    backend = shutil.which('p-accept')
    if not backend:
        if '--help' in args or '-h' in args:
            print('Lemvo Peers — lemvo-peers.py evaluate --candidate PAPER.pdf --venue VENUE --year YEAR\n'
                  'Requires the optional p-accept CLI and authorization for external manuscript processing.')
            return 0
        print('Lemvo Peers evaluation requires the optional p-accept CLI on PATH. '
              'Only use it for a manuscript authorized for external processing. '
              'Local list and search remain available.', file=sys.stderr)
        return 127
    return subprocess.call([backend] + args)


if __name__ == '__main__':
    raise SystemExit(main())
