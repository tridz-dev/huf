"""One-shot local use: ``python -m huf_runner.ops WORKSPACE OP '{"path": "a.txt"}'``."""

import json
import sys

from . import Executor


def main(argv=None) -> int:
	argv = sys.argv[1:] if argv is None else argv
	if len(argv) < 2:
		print("usage: python -m huf_runner.ops WORKSPACE OP [JSON_PARAMS]", file=sys.stderr)
		return 2
	res = Executor(argv[0]).run(argv[1], json.loads(argv[2]) if len(argv) > 2 else {})
	print(json.dumps(res))
	return 0 if res["ok"] else 1


if __name__ == "__main__":
	sys.exit(main())
