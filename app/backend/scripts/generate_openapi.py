"""Write the OpenAPI schema to openapi.json, or check that the file is current."""

import argparse
import json
import sys
from pathlib import Path

from todo_backend.main import app

SCHEMA_FILE = Path(__file__).parents[1] / "openapi.json"


class Options(argparse.Namespace):
    """Command line options."""

    check: bool = False


def main() -> int:
    """Write or check the schema file and return the exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--check", action="store_true", help="fail if the file is out of date"
    )
    options = parser.parse_args(namespace=Options())
    schema = json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
    if not options.check:
        _ = SCHEMA_FILE.write_text(schema, encoding="utf-8")
        return 0
    if SCHEMA_FILE.exists() and SCHEMA_FILE.read_text(encoding="utf-8") == schema:
        return 0
    print("openapi.json is out of date. Run: uv run scripts/generate_openapi.py")
    return 1


if __name__ == "__main__":
    sys.exit(main())
