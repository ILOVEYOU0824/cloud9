"""One command for judges: build every file the dashboard needs, then start it.

    python -m riot.setup              # build, then open the dashboard on http://127.0.0.1:8765
    python -m riot.setup --no-serve   # build only

Needs the GRID starter data next to this repository (or STL_DATA_DIR pointing at it) and
`pip install -r requirements.txt`. No Riot API key: solo queue stats come from riot/solo_snapshot.json.gz.
"""
import importlib.util
import runpy
import subprocess
import sys
import time

STEPS = [
    ("GRID drafts", ["fearless.extract"]),
    ("GRID game events", ["fearless.macro"]),
    ("GRID player stats", ["fearless.player_stats"]),
    ("Champion data from Data Dragon (needs internet)", ["riot.ddragon"]),
    ("Draft model", ["riot.model", "build"]),
    ("Game-plan stats", ["riot.plan"]),
]


def build(run=subprocess.run):
    if importlib.util.find_spec("zstandard") is None:
        raise SystemExit("Missing package. Run:  pip install -r requirements.txt")
    from fearless.extract import DATA_DIR
    if not (DATA_DIR / "meta" / "games.csv").exists():
        raise SystemExit(f"GRID data not found in {DATA_DIR}.\n"
                         "Clone it next to this repository or set STL_DATA_DIR (see README, Quick start).")
    for i, (label, cmd) in enumerate(STEPS, 1):
        print(f"[{i}/{len(STEPS)}] {label} ...", flush=True)
        start = time.time()
        if run([sys.executable, "-m", *cmd]).returncode:
            raise SystemExit(f"Step {i}/{len(STEPS)} ({label}) failed. "
                             "Fix the error above, then run  python -m riot.setup  again.")
        print(f"      done in {time.time() - start:.0f}s", flush=True)


def main():
    build()
    print("All files built.", flush=True)
    if "--no-serve" not in sys.argv:
        runpy.run_module("riot.server", run_name="__main__")


if __name__ == "__main__":
    main()
