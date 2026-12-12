# Any configured provider works. I used a local fake one, and each run completed.
import os
from pathlib import Path
from openminion import Agent

root = Path(os.environ["OPENMINION_HOME"]) / ".openminion"
def report(label):
    for db in ("policy/policy.db", "authored_tools/store.sqlite"):
        files = list((root / f"{db}.bak").glob("*.sqlite"))
        print(f"{label:12} {db:28} {len(files)} snapshots, {sum(f.stat().st_size for f in files) // 1024} KiB")

report("after setup")
for n in range(1, 4):
    agent = Agent(name="probe")
    agent.run("hi")
    agent.close()
    report(f"after run {n}")
