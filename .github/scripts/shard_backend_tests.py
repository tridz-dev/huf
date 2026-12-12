#!/usr/bin/env python3
"""Print the dotted test modules for one shard of the backend suite.

usage: shard_backend_tests.py <shard-index 0-based> <shard-count> [repo-root]

Modules are balanced greedily by file size (largest first) so shards finish in
similar time. The assignment is deterministic for a given tree.
"""
import sys
from pathlib import Path

index, count = int(sys.argv[1]), int(sys.argv[2])
root = Path(sys.argv[3] if len(sys.argv) > 3 else ".")
files = sorted(root.glob("huf/**/test_*.py"))
files = [f for f in files if "node_modules" not in f.parts]
files.sort(key=lambda f: (-f.stat().st_size, str(f)))
loads = [0] * count
buckets = [[] for _ in range(count)]
for f in files:
    i = loads.index(min(loads))
    buckets[i].append(f)
    loads[i] += f.stat().st_size + 2000  # per-module startup overhead weight
for f in sorted(buckets[index]):
    print(".".join(f.relative_to(root).with_suffix("").parts))
