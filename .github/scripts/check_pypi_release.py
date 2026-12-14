#!/usr/bin/env python3
"""Fail publication when the release version is already on PyPI."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

TAG_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+|\.post[0-9]+|\.dev[0-9]+)?$")


def main() -> None:
    ref_name = os.environ["GITHUB_REF_NAME"]
    if not TAG_RE.fullmatch(ref_name):
        raise SystemExit(f"Unexpected release ref name: {ref_name!r}")
    version = ref_name.removeprefix("v")
    try:
        with urllib.request.urlopen(
            "https://pypi.org/pypi/herohealth/json", timeout=30
        ) as response:
            data = json.load(response)
    except urllib.error.URLError as err:
        raise SystemExit(f"Unable to query PyPI: {err}") from err

    artifacts = data.get("releases", {}).get(version)
    if not artifacts:
        print(f"PyPI does not yet list herohealth {version}.")
        return

    print(f"Version {version} is already on PyPI:", file=sys.stderr)
    for item in artifacts:
        digests = item.get("digests") or {}
        digest = digests.get("sha256", "")
        print(f"  {item.get('filename')} sha256={digest}", file=sys.stderr)
    raise SystemExit(1)


if __name__ == "__main__":
    main()
