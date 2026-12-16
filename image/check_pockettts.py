"""Build guard for the PocketTTS layer (see Dockerfile).

The layer installs two wheels with --no-deps, so nothing upstream installed
can move: not torch, not numpy. That is only safe while the image already
holds everything PocketTTS declares. This script fails the image build when
it does not, instead of leaving an engine that breaks at the first request.
"""

from __future__ import annotations

import sys
from importlib.metadata import PackageNotFoundError, requires, version
from typing import Callable, Iterable, Optional

try:
    from packaging.requirements import Requirement
except ImportError:  # a bare interpreter that still has pip
    from pip._vendor.packaging.requirements import Requirement

PACKAGE = "pocket-tts"


def installed_version(name: str) -> Optional[str]:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def unmet(
    declared: Iterable[str],
    lookup: Callable[[str], Optional[str]] = installed_version,
) -> list[str]:
    """Requirements that the environment does not satisfy.

    Requirements behind an extra are optional and skipped. A local version
    such as 2.10.0+cu128 satisfies a public specifier such as >=2.5.0.
    """
    problems = []
    for line in declared:
        requirement = Requirement(line)
        if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
            continue
        have = lookup(requirement.name)
        if have is None:
            problems.append(f"{requirement.name} is not installed (needs {line})")
        elif not requirement.specifier.contains(have, prereleases=True):
            problems.append(f"{requirement.name} {have} does not satisfy {line}")
    return problems


def main() -> int:
    declared = requires(PACKAGE)
    if declared is None:
        print(f"{PACKAGE} is not installed", file=sys.stderr)
        return 1
    problems = unmet(declared)
    if problems:
        print(f"{PACKAGE} cannot run in this image:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    # The import upstream's engine probe makes (backend/engines/pockettts).
    import pocket_tts  # noqa: F401

    import torch

    print(
        f"{PACKAGE} {version(PACKAGE)} is ready: every declared requirement "
        f"is met by the image (torch {torch.__version__})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
