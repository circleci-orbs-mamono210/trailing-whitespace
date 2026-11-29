#!/usr/bin/env python3
"""Compare the packed v1.0.0 execute command with the check job at HEAD.

Run `python3 tests/test-packed-check.py` with the CircleCI CLI, PyYAML, Git,
Bash and tar. The CLI compiles an inline config without publishing either orb.
Both steps then use the same local Bash and Git. For container evidence, set
PACKED_CHECK_IMAGE to the image reference used to launch the test.
"""

import argparse
import copy
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "https://github.com/circleci-orbs-mamono210/trailing-whitespace.git"
BASE = "f20aa55a8646e09570f7cc63c7b50fbeb1ed9773"


def pack(repository, revision, destination):
    destination.mkdir()
    archive = subprocess.check_output(["git", "archive", revision, "--", "src"], cwd=repository)
    subprocess.run(["tar", "-xf", "-", "-C", destination], input=archive, check=True)
    return yaml.safe_load(subprocess.check_output(["circleci", "orb", "pack", destination / "src"]))


def compiled_steps(work, head):
    baseline_repo = ROOT
    has_base = subprocess.run(
        ["git", "cat-file", "-e", BASE + "^{commit}"], cwd=ROOT, stderr=subprocess.DEVNULL
    )
    if has_base.returncode != 0:
        # Shallow checkouts may lack v1.0.0. Fetch the pinned object into scratch.
        baseline_repo = work / "baseline.git"
        subprocess.run(["git", "init", "--bare", "-q", baseline_repo], check=True)
        subprocess.run(["git", "fetch", "-q", "--no-tags", "--depth=1", UPSTREAM, BASE],
                       cwd=baseline_repo, check=True)
    config = {
        "version": 2.1,
        "orbs": {
            "baseline": pack(baseline_repo, BASE, work / "baseline"),
            "candidate": pack(ROOT, head, work / "candidate"),
        },
        "jobs": {
            "baseline-check": {
                "executor": "baseline/default",
                "steps": ["checkout", "baseline/execute"],
            },
        },
        "workflows": {
            "compare": {
                "jobs": ["baseline-check", {"candidate/check": {"name": "candidate-check"}}],
            },
        },
    }
    config_file = work / "config.yml"
    config_file.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    processed = yaml.safe_load(subprocess.check_output(["circleci", "config", "process", config_file]))
    jobs = processed["jobs"]
    scripts = {}
    for name in ("baseline-check", "candidate-check"):
        job = jobs[name]
        steps = job["steps"]
        if len(steps) != 2 or steps[0] != "checkout" or set(steps[1]) != {"run"}:
            raise ValueError(f"{name}: expected checkout followed by one run step")
        run = steps[1]["run"]
        if not isinstance(run, dict) or set(run) - {"name", "command"} or not run.get("command"):
            raise ValueError(f"{name}: cannot replay the expanded run step as a Bash command")
        scripts[name] = run["command"]
    if jobs["baseline-check"]["docker"] != jobs["candidate-check"]["docker"]:
        raise ValueError("The expanded jobs select different Docker images")
    print("Configured executor image:", jobs["candidate-check"]["docker"][0]["image"])
    return scripts


def capture(command, directory, env):
    run = subprocess.run(command, cwd=directory, env=env, capture_output=True)
    # Decode without newline conversion. surrogateescape preserves non-UTF-8 bytes.
    return {
        "exit": run.returncode,
        "stdout": run.stdout.decode("utf-8", "surrogateescape"),
        "stderr": run.stderr.decode("utf-8", "surrogateescape"),
    }


def tracked_repo(directory, files, env):
    subprocess.run(["git", "init", "-q", directory], env=env, check=True)
    for name, data in files.items():
        (directory / name).write_bytes(data)
    subprocess.run(["git", "-c", "core.autocrlf=false", "add", "--", *files],
                   cwd=directory, env=env, check=True)


def fixtures(work, env):
    clean = {"clean.txt": b"clean LF\nclean CRLF\r\n"}
    tracked_repo(work / "clean", clean, env)
    yield "clean", 0, "", ""

    ignored = work / "ignored"
    tracked_repo(ignored, {**clean, "binary.dat": b"binary\0payload \nsecond\t\r\n"}, env)
    (ignored / "untracked.txt").write_bytes(b"untracked \nuntracked\t\r\n")
    yield "ignored", 0, "", ""

    for ending, eol in (("lf", "\n"), ("crlf", "\r\n")):
        for whitespace, suffix in (("space", " "), ("tab", "\t")):
            case = f"{ending}-{whitespace}"
            filename = case + ".txt"
            body = eol.join(["first", "violation" + suffix, "last", ""])
            tracked_repo(work / case, {filename: body.encode("ascii")}, env)
            yield case, 1, f"{filename}:2:violation{suffix}{eol}", ""

    outside = work / "git-error"
    outside.mkdir()
    git = capture(["git", "grep", "-nI", "-E", "-e", "[[:blank:]]+$",
                   "-e", "[[:blank:]]+\r$", "--"], outside, env)
    if git["exit"] <= 1 or not git["stderr"]:
        raise ValueError(f"Expected native git grep to fail outside the worktree: {git!r}")
    print("Native git grep outside the worktree:", json.dumps(git))
    yield "git-error", git["exit"], "", git["stderr"] + "Failed to execute trailing whitespace check.\n"


def compare(cases):
    required = {"clean", "ignored", "lf-space", "lf-tab", "crlf-space", "crlf-tab", "git-error"}
    if set(cases) != required:
        raise ValueError("The comparison requires all seven fixture results")
    for name, case in cases.items():
        reference = case["baseline-check"]
        expected_exit, hit, expected_stderr = case["expected"]
        stdout_ok = reference["stdout"].startswith(hit) if hit else reference["stdout"] == ""
        if reference["exit"] != expected_exit or not stdout_ok or reference["stderr"] != expected_stderr:
            print(f"{name}: baseline did not meet the fixture expectation: {reference!r}", file=sys.stderr)
            return 1
        for field, value in reference.items():
            actual = case["candidate-check"][field]
            if actual != value:
                print(f"{name}: {field} differs: baseline={value!r}, candidate={actual!r}", file=sys.stderr)
                return 1
    return 0


def verdict(label, cases, expected_exit):
    # Run the same checker as a process so each reported status is its real exit code.
    print(f"{label} (expect {expected_exit})", flush=True)
    result = subprocess.run([sys.executable, __file__, "--compare"],
                            input=json.dumps(cases).encode("ascii"))
    print(f"{label}: comparison exit={result.returncode}", flush=True)
    return result.returncode


def test(work):
    head = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD^{commit}"],
                                   cwd=ROOT, text=True).strip()
    print(f"Baseline: {UPSTREAM} @ {BASE}\nCandidate: HEAD @ {head}")
    print("Runner image:", os.environ.get("PACKED_CHECK_IMAGE", "(not supplied)"))
    print("Runner:", platform.platform())
    for command in (["git", "--version"], ["bash", "--version"], ["circleci", "version"]):
        print(subprocess.check_output(command, text=True).splitlines()[0])
    scripts = compiled_steps(work, head)
    env = {
        "PATH": os.environ["PATH"], "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ATTR_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(work),
    }
    cases = {}
    for name, code, hit, stderr in fixtures(work, env):
        results = {label: capture(["bash", "-eo", "pipefail", "-c", script], work / name, env)
                   for label, script in scripts.items()}
        print(json.dumps({"case": name, **results}), flush=True)
        cases[name] = {"expected": [code, hit, stderr], **results}

    if verdict("Unmodified", cases, 0) != 0:
        return 1
    controls = [
        ("Exit only", "clean", "exit", 1),
        ("Diagnostic only", "git-error", "stderr", cases["git-error"]["candidate-check"]["stderr"]
         + "altered diagnostic\n"),
    ]
    for label, name, field, value in controls:
        trial = copy.deepcopy(cases)
        trial[name]["candidate-check"][field] = value
        if verdict(label, trial, 1) != 1:
            raise ValueError(f"{label}: expected the comparison to detect the changed {field}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", help="compare captured cases from JSON on stdin")
    args = parser.parse_args()
    try:
        if args.compare:
            sys.exit(compare(json.load(sys.stdin)))
        with tempfile.TemporaryDirectory(prefix="packed-check-") as directory:
            sys.exit(test(Path(directory).resolve()))
    except (OSError, KeyError, TypeError, ValueError, subprocess.CalledProcessError, yaml.YAMLError) as error:
        print(f"Test setup or input error: {error}", file=sys.stderr)
        sys.exit(2)
