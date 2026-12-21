"""Stand in for an agent without credentials, network calls or generated code."""

import sys
from pathlib import Path


def simulate_role(role):
    """Check the input files and emit an unmistakable rehearsal result."""
    if not Path("intent.md").read_text() or not Path("role.md").read_text():
        return 1
    Path("result.md").write_text(
        f"# Simulation of {role}\n\nThe launcher supplied the role and frozen intent. "
        "No agent ran. This is neither an acceptance contract nor an approved plan.\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(simulate_role(sys.argv[1]))
