#!/usr/bin/env python3
"""Run:  python arb.py nba   |   python arb.py nfl --props   |   python arb.py --help"""
import sys

from arbscan.cli import main

if __name__ == "__main__":
    sys.exit(main())
