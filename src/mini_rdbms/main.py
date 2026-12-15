"""Command-line SQL shell."""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    """Run an interactive SQL shell or execute a SQL script."""
    from mini_rdbms.integration.database import Database
    from mini_rdbms.integration.session import Session

    arguments = argparse.ArgumentParser(description="Mini RDBMS SQL shell")
    arguments.add_argument("script", nargs="?", help="SQL script file to execute")
    default_database = Path.cwd() / "data" / "minirdb.db"
    arguments.add_argument("--database", default=str(default_database))
    options = arguments.parse_args()
    session = Session(Database(options.database))

    def run(source):
        for number, (_, result) in enumerate(session.batch(source), 1):
            print(number, result.value if result.is_ok else f"{result.error.category} error: {result.error}")
            if not result.is_ok:
                return False
        return True

    try:
        if options.script:
            if not run(Path(options.script).read_text(encoding="utf-8")):
                raise SystemExit(1)
            return
        print("Mini RDBMS. Enter SQL, or EXIT to quit.")
        while True:
            try:
                line = input("minirdb> ")
            except EOFError:
                break
            if line.strip().upper() in {"EXIT", "QUIT"}:
                break
            run(line)
    finally:
        session.close()
        session.database.close()


if __name__ == "__main__":
    main()
