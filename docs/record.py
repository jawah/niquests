"""Record the public native examples. Only run this command on reviewed source.

Use Python 3.12 in a clean environment from the repository root.
    python -m pip install -r docs/requirements-record.txt '.[rtls,utls,ws,ocsp]'
    python docs/record.py
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from contextlib import nullcontext
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import recipes
import tomllib

DOCS = Path(__file__).parent.resolve()
OUTPUT = DOCS / "recordings.json"
FENCE = re.compile(r"^( *)```\{\.python \.record-([\w-]+)\}\n(.*?)^\1```$", re.MULTILINE | re.DOTALL)
PACKAGES = ["niquests", "urllib3-future", "qh3", "rtls", "utls", "wsproto", "httpx", "aiohttp", "requests"]
HOME = ["multiplexing", "backends", "engines", "dns"]


def examples():
    result = {}
    for guide in sorted((DOCS / "content").rglob("*.md")):
        for _, key, source in FENCE.findall(guide.read_text()):
            if key in result:
                raise ValueError(f"Duplicate recording {key}")
            result[key] = textwrap.dedent(source).rstrip()
    return result


def digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def dependencies():
    project = tomllib.loads((DOCS.parent / "pyproject.toml").read_text())["project"]
    extras = project["optional-dependencies"]
    return digest(json.dumps([project["dependencies"], *(extras[k] for k in ("rtls", "utls", "http3", "ws"))]))


def check(sources, recordings, release):
    captures = recordings["examples"]
    if recordings["packages"]["niquests"] != release or recordings["dependencies"] != dependencies():
        raise ValueError("Niquests or its dependencies changed. Reinstall the project and run python docs/record.py")
    if set(captures) != set(sources) or not set(HOME) <= set(sources):
        raise ValueError("Recording list changed. Run python docs/record.py")
    comparison = captures["multiplexing"]["comparison"]
    for mode in ("sequential", "multiplexed"):
        slow, fast = comparison[mode]["/delay/1"], comparison[mode]["/get"]
        assert 0 <= slow[0] < slow[1] and 0 <= fast[0] < fast[1]
        assert (fast[0] >= slow[1]) == (mode == "sequential")
    for package in PACKAGES:
        assert recordings["packages"][package], package
    for name, code in sources.items():
        compile(code, name, "exec")
        capture = captures[name]
        if capture["source"] != digest(code):
            raise ValueError(f"Stale recording for {name}. Run python docs/record.py")
        previous = 0
        for stamp, line in capture["lines"]:
            assert previous <= stamp <= capture["duration"] and isinstance(line, str), name
            previous = stamp
        assert capture["lines"] and capture["duration"] > 0, name


def capture(code, name="example"):
    with tempfile.TemporaryDirectory() as work:

        def timestamp():
            return (time.monotonic_ns() - start) // 1_000_000

        args = ["example.sock"] if name.startswith("unix-") else []
        script = name + ".py"
        (Path(work) / script).write_text(code + "\n")
        options = ["-m", "pytest", "-q"] if name == "test_client" else []
        command = [sys.executable, "-I", "-u", *options, script, *args]
        # Include tqdm's progress output for the two file transfer recipes.
        stderr = subprocess.STDOUT if name.removesuffix("_async") in {"download", "upload"} else None
        service = recipes.unix_service(Path(work) / args[0]) if args else nullcontext()
        with service, subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr, text=True, cwd=work) as process:
            start = time.monotonic_ns()
            timer = threading.Timer(45, process.kill)
            timer.start()
            try:
                lines = [[timestamp(), line.rstrip("\n")] for line in process.stdout]
                if process.wait():
                    raise RuntimeError("The native example failed. No recordings were replaced.")
            finally:
                timer.cancel()
            duration = timestamp()
    result = {"source": digest(code), "duration": duration, "lines": lines}
    if options:
        result["options"] = options
    if args:
        result["args"] = args
    return result


def record_comparison():
    """Compare the two schedules over a warm connection, ending each bar at the response hook."""
    from niquests import Session

    base = "https://httpbingo.org"
    runs = {}

    def mark(response, **kwargs):
        timings[response.request.path_url].append(round((time.perf_counter() - start) * 1000))
        response.raise_for_status()
        assert response.conn_info.http_version == protocol
        assert not response.conn_info.established_latency, "Connection changed during comparison"

    with Session(multiplexed=True, timeout=15) as session:
        warm = session.get(base + "/get")
        session.gather()
        warm.raise_for_status()
        protocol = warm.conn_info.http_version
        session.hooks["response"].append(mark)
        for mode in ("sequential", "multiplexed"):
            timings = {}
            start = time.perf_counter()
            for path in ("/delay/1", "/get"):
                timings[path] = [round((time.perf_counter() - start) * 1000)]
                response = session.get(base + path)
                assert response.lazy, "This recording requires HTTP/2 or HTTP/3"
                if mode == "sequential":
                    session.gather()
            session.gather()
            runs[mode] = timings
    return {"protocol": protocol.value, **runs}


def main():
    sources = examples()
    data = {
        "python": platform.python_implementation() + " " + platform.python_version(),
        "platform": platform.system(),
        "recorded": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "packages": {name: version(name) for name in PACKAGES},
        "dependencies": dependencies(),
        "examples": {},
    }
    for name, code in sources.items():
        print(f"Recording {name}", flush=True)
        result = capture(code, name)
        if name == "multiplexing":
            result["comparison"] = record_comparison()
        data["examples"][name] = result
        print(result["lines"], flush=True)
    check(sources, data, data["packages"]["niquests"])
    OUTPUT.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
