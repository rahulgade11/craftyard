"""Local deterministic adapter: bounded bytes in, bounded bytes out, no model."""

import json
import re
import sys

from fixtures import QUESTION, REFERENCE, SPEC, test_source


def respond(request):
    name, source = request["path"], request["source"]
    if request["task"] == QUESTION:
        for n, line in enumerate(source.splitlines(), 1):
            if re.fullmatch("catalog color: [a-z]{1,16}", line):
                return f"{name}:{n}: {line}"
    if request["task"] == SPEC and name == REFERENCE:
        match = re.fullmatch(r'COLOR = "([a-z]{1,16})"\n', source)
        if match:
            return test_source(match[1])
    raise ValueError("unsupported synthetic task")


if __name__ == "__main__":
    payload = sys.stdin.buffer.read(32769)
    if len(payload) > 32768:
        sys.exit(1)
    sys.stdout.write(respond(json.loads(payload)))
