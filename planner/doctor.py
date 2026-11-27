"""Print the setup status. `python -m planner.doctor` reads local state only; add --online to call Gemini for real."""

import argparse
import json
import sys

from planner import diagnostics


def problems_in(health):
    problems = []
    if not health["python"]["supported"]:
        problems.append("Python " + health["python"]["version"] + " is older than " + health["python"]["minimum"] + ".")
    for section in ("database", "gemini"):
        if health[section].get("problem"):
            problems.append(health[section]["problem"])
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check the local setup of the planner.")
    parser.add_argument("--online", action="store_true", help="Also make real Gemini generation and embedding calls")
    arguments = parser.parse_args(argv)
    health = diagnostics.basic_health()
    print(json.dumps(health, indent=2))
    problems = problems_in(health)
    if arguments.online:
        result = diagnostics.connectivity_check()
        print(json.dumps(result, indent=2))
        for check in result["checks"]:
            if not check["ok"] and check["advice"] not in problems:
                problems.append(check["check"] + ": " + check["advice"])
    if problems:
        print("\nProblems:")
        for problem in problems:
            print("- " + problem)
        return 1
    print("\nEverything checked is ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
