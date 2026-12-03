import os, pathlib, subprocess, sys, tempfile, xml.etree.ElementTree as ET
MUTATIONS = [
    ("password value not redacted", "coldmemory/redact.py", "    for pattern in _AFTER_PREFIX:\n        text = pattern.sub(lambda m: m[\"keep\"] + MARK, text)\n", ""),
    ("changed bundle file accepted", "coldmemory/cartridge_spec.py", "and sha256_file(path / name) != digest:", "and False:"),
    ("unexpected bundle file accepted", "coldmemory/cartridge_spec.py", "found != expected | {\"SHA256SUMS\"} or ", ""),
    ("edited file reported as unchanged", "coldmemory/verifier.py", "\"current\" if then[\"sha256\"] == note.sha256 else \"current, changed since compile\"", "\"current\""),
    ("changed file on disk trusted", "coldmemory/verifier.py", "if fresh is None or fresh.sha256 != note.sha256:", "if fresh is None:"),
    ("stale note not replaced", "coldmemory/verifier.py", "if self.corpus.notes[k].sections] if note.stale else []", "if self.corpus.notes[k].sections] if False else []"),
]
env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
caught = 0
with tempfile.TemporaryDirectory(prefix="mutation-junit-") as tmp_dir:
    for idx, (name, rel, old, new) in enumerate(MUTATIONS):
        path = pathlib.Path(rel)
        original = path.read_text(encoding="utf-8")
        assert original.count(old) == 1, (name, original.count(old))
        report = pathlib.Path(tmp_dir) / f"mut-{idx}.xml"
        path.write_text(original.replace(old, new), encoding="utf-8")
        try:
            run = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-x", f"--junitxml={report}"],
                capture_output=True,
                text=True,
                env=env,
            )
        finally:
            path.write_text(original, encoding="utf-8")
        lines = (run.stdout.strip() or run.stderr.strip()).splitlines()
        tail = lines[-1] if lines else f"exit {run.returncode}"
        failures = errors = 0
        if report.is_file():
            root = ET.fromstring(report.read_text(encoding="utf-8"))
            failures = len(root.findall(".//testcase/failure"))
            errors = len(root.findall(".//testcase/error"))
        ok = run.returncode == 1 and failures > 0 and errors == 0
        caught += ok
        if ok:
            status = "CAUGHT "
        elif run.returncode == 0:
            status = "MISSED "
        else:
            status = f"ERROR(exit={run.returncode},failures={failures},errors={errors}) "
        print(status + name + " :: " + tail)
print(f"{caught}/{len(MUTATIONS)} mutations caught")
sys.exit(caught != len(MUTATIONS))
