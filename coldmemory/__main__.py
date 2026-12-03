"""Build and manage ColdMemory bundles."""

import argparse
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import cartridge_spec as spec
from .ingest import parse_source
from .mcp_server import Server

REMOTE = ("model-dir", "base-gguf", "llama-source", "llama-server")


def compile_(args):
    policy = json.loads(args.policy.read_text(encoding="utf-8")) if args.policy else None
    bundle = spec.compile_bundle(args.store, args.id, [parse_source(s) for s in args.source], args.scope,
                                 sign_key=args.sign_key, policy=policy)
    counts = bundle.manifest["counts"]
    print(f"{args.id} {bundle.revision}: {counts['notes']} notes, {counts['train']} train rows, "
          f"{counts['val']} validation rows")
    for reason, count in sorted(bundle.manifest["skipped"].items()):
        print(f"skipped {count}: {reason}")
    if counts["outdated_approved_notes"]:
        print(f"left out {counts['outdated_approved_notes']} approved notes because their sources changed")
    return bundle


def train(args):
    """Compile, train over ssh, then sign the result. The new revision is not activated."""
    bundle = compile_(args)
    remote = f"coldmemory-{bundle.revision}"
    command = [args.python, f"{remote}/train_cartridge.py", "--data", remote, "--out", f"{remote}/out"]
    for name in REMOTE:
        command += [f"--{name}", getattr(args, name.replace("-", "_"))]
    with tempfile.TemporaryDirectory(prefix=".train-", dir=Path(args.store).expanduser() / args.id) as work:
        upload, result = Path(work) / remote, Path(work) / "out"
        steps = [["scp", "-q", "-r", str(upload), f"{args.host}:{remote}"],
                 ["ssh", args.host, subprocess.list2cmdline(command)],
                 ["scp", "-q", "-r", f"{args.host}:{remote}/out", str(result)]]
        if args.dry_run:
            for step in steps:
                print("would run:", shlex.join(step))
            return
        upload.mkdir(mode=0o700)
        for name in ("memory.json", "train.jsonl", "val.jsonl"):
            shutil.copy(bundle.path / name, upload)
        shutil.copy(Path(__file__).with_name("train_cartridge.py"), upload)
        for step in steps:
            subprocess.run(step, check=True)
        trained = spec.attach(args.store, args.id, bundle.revision, result, args.key, args.creator, args.release,
                              args.license, scope_key=args.sign_key)
    print(f"trained revision {trained.revision} is ready but not live")
    print(f"training data is still in {remote} on {args.host}; delete it once you have checked the result")


def ask(args):
    print(Server(args.store, [args.scope], args.backend, args.url, trust_keys=args.trust_key,
                 local_unsigned=args.local_unsigned).memory_ask(args.query, args.id or "auto"))


def status(args):
    print(Server(args.store, [args.scope], trust_keys=args.trust_key, local_unsigned=args.local_unsigned).memory_status())


def activate(args):
    print(f"live: {spec.activate(args.store, args.id, args.revision).revision}")


def queue(args):
    for entry in spec.read_queue(args.store, args.id):
        print(f"{entry['id']} {'approved' if entry['approved'] else 'waiting'}: {entry['title']}: {entry['decision']}")
        print("  sources: " + ", ".join(s["key"] for s in entry["sources"]))


def approve(args):
    print(f"approved: {spec.approve(args.store, args.id, args.entry)['title']}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="coldmemory", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, run, text, ident=True):
        sub = commands.add_parser(name, help=text)
        sub.set_defaults(run=run)
        sub.add_argument("--store", required=True)
        if ident is not None:
            sub.add_argument("--id", required=ident)
        return sub

    for name, run, text in (("compile", compile_, "build a bundle from notes and repos (CPU)"),
                            ("train", train, "compile, train on an ssh GPU host, then sign")):
        sub = command(name, run, text)
        sub.add_argument("--source", action="append", required=True, help="obsidian:/path, notion:/path or repo:/path")
        sub.add_argument("--scope", default="private")
        sub.add_argument("--sign-key", type=Path)
        sub.add_argument("--policy", type=Path, help="release policy JSON for non-private scopes")
    for name in ("host", "python", *REMOTE, "key", "creator"):
        sub.add_argument(f"--{name}", required=True)
    sub.add_argument("--release", default="1.0.0")
    sub.add_argument("--license", choices=(spec.PRIVATE, *spec.OPEN_LICENSES), default=spec.PRIVATE,
                     help="private-local (default) keeps the cartridge on your machines; an open license marks it "
                          "shareable for v2 hosts")
    sub.add_argument("--dry-run", action="store_true", help="compile, then print the remote steps without running them")

    sub = command("activate", activate, "make a revision live; with no --revision, go back one")
    sub.add_argument("--revision")
    command("queue", queue, "list notes that agents recorded")
    command("approve", approve, "approve one recorded note").add_argument("entry")
    sub = command("status", status, "show what changed since compile", ident=None)
    sub.add_argument("--scope", default="private")
    sub = command("ask", ask, "ask one question", ident=False)
    sub.add_argument("--scope", default="private")
    sub.add_argument("--backend", choices=("disk", "mock", "llama-server"), default="disk")
    sub.add_argument("--url")
    sub.add_argument("query")

    for name in ("ask", "status"):
        commands.choices[name].add_argument("--trust-key", action="append", default=[], metavar="SCOPE=PUBKEY")
        commands.choices[name].add_argument("--local-unsigned", action="store_true")
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"coldmemory: {error}")


if __name__ == "__main__":
    main()
