#!/usr/bin/env python3
"""Run a real test suite once per fault, in disposable containers. Runs inside WSL as root.

Usage: run.py httpx|demo FAULTS_FOLDER OUT.json

Three unchanged runs come first, at the same time, so that tests which fail or vary without
any fault are known. Each run gets one CPU; three at a time fit this machine.
"""

import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

SLOTS = 3
TIMEOUT = 400
HERE = Path(__file__).resolve().parent
DEMO = Path("/srv/demo/template")
LIMITS = ["--cpus=1", "--memory=1500m", "--pids-limit=512"]
PYTEST = ["python", "-m", "pytest", "-q", "--tb=no", "-rfEs", "-p", "no:cacheprovider"]


def sh(
    command: list[str], timeout: int = 600, **options: object
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        **options,
    )  # type: ignore[call-overload,no-any-return]


class Httpx:
    prefix = ""

    def start(self, slot: int) -> None: ...

    def stop(self, slot: int) -> None: ...

    def run(self, slot: int, mount: list[str]) -> list[str]:
        return ["docker", "run", "--rm", f"--name=eval{slot}", "--network=none", *LIMITS, *mount,
                "eval-httpx", *PYTEST]  # fmt: skip

    def target(self, file: str) -> str:
        return f"/work/{file}"


class Demo:
    prefix = "backend/"

    def compose(self, slot: int) -> list[str]:
        files = [
            "compose.yml",
            "compose.override.yml",
            str(HERE.parent / "demo-tests/no-ports.yml"),
        ]
        return ["docker", "compose", "-p", f"eval{slot}", *(a for f in files for a in ("-f", f))]

    def sql(self, slot: int, *commands: str) -> None:
        options = [a for c in commands for a in ("-c", c)]
        done = sh(
            [*self.compose(slot), "exec", "-T", "db", "psql", "-qU", "postgres", *options], cwd=DEMO
        )
        if done.returncode:
            raise RuntimeError(done.stderr[-500:])

    def start(self, slot: int) -> None:
        for step in (["up", "-d", "--wait", "db", "mailpit"],
                     ["run", "--rm", "-T", "backend", "bash", "scripts/prestart.sh"]):  # fmt: skip
            done = sh([*self.compose(slot), *step], cwd=DEMO)
            if done.returncode:
                raise RuntimeError(done.stderr[-500:])
        self.sql(slot, "CREATE DATABASE clean TEMPLATE app")

    def stop(self, slot: int) -> None:
        sh([*self.compose(slot), "down", "-v", "--remove-orphans"], cwd=DEMO)

    def run(self, slot: int, mount: list[str]) -> list[str]:
        # Every run starts from the same data.
        self.sql(
            slot, "DROP DATABASE IF EXISTS app WITH (FORCE)", "CREATE DATABASE app TEMPLATE clean"
        )
        tests = ["-v", f"{DEMO}/backend/tests:/app/backend/tests:ro"]
        return [*self.compose(slot), "run", "--rm", "-T", f"--name=eval{slot}-tests", "-e",
                "FASTAPI_ENV=development", *mount, *tests, "backend", *PYTEST, "tests/"]  # fmt: skip

    def target(self, file: str) -> str:
        return f"/app/{file}"


def main() -> None:
    suite: Httpx | Demo = Httpx() if sys.argv[1] == "httpx" else Demo()
    folder, out = Path(sys.argv[2]), Path(sys.argv[3])
    data = json.loads((folder / "faults.json").read_text())
    slots: Queue[int] = Queue()

    def execute(fault: dict[str, str] | None) -> dict[str, object]:
        slot = slots.get()
        started = time.time()
        try:
            mount = []
            if fault:
                source = folder / f"{fault['name']}.py"
                mount = ["-v", f"{source}:{suite.target(fault['file'])}:ro"]
            command = suite.run(slot, mount)
            try:
                done = sh(command, timeout=TIMEOUT, cwd=DEMO)
                output, code = done.stdout, done.returncode
            except subprocess.TimeoutExpired:
                sh(["docker", "rm", "-f", f"eval{slot}", f"eval{slot}-tests"])
                output, code = "", -1
        finally:
            slots.put(slot)
        failed = re.findall(
            r"^(?:FAILED|ERROR) (\S+?\.py(?:::.+?)?)(?: - .*)?$", output, re.MULTILINE
        )
        ran = re.search(r"^(?:=+ )?(\d+ .*) in [\d.]+s", output, re.MULTILINE)
        result: dict[str, object] = {
            "exit": code,
            "failed": sorted({suite.prefix + f for f in failed}),
            "summary": ran[1] if ran else output[-300:],
            "seconds": round(time.time() - started),
        }
        print(
            fault["name"] if fault else "unchanged",
            code,
            len(failed),
            result["summary"],
            flush=True,
        )
        return {**fault, **result} if fault else result

    try:
        with ThreadPoolExecutor(SLOTS) as pool:
            list(pool.map(suite.start, range(SLOTS)))
            for slot in range(SLOTS):
                slots.put(slot)
            data["unchanged"] = list(pool.map(execute, [None] * SLOTS))
            data["faults"] = list(pool.map(execute, data["faults"]))
    finally:
        for slot in range(SLOTS):
            suite.stop(slot)
    out.write_text(json.dumps(data, indent=1))


if __name__ == "__main__":
    main()
