# ColdMemory v0.3

ColdMemory gives any MCP client short answers from your notes and repos. Each answer quotes live files, with the exact path and lines.

- **It works today without a GPU.** Disk search is the default.
- **Trained cartridges are optional and unproven.** The training path has not been run. Until a cartridge beats disk search on sealed questions, use disk only.
- **It needs** Linux, Python 3.11 or newer (tested on 3.14.4), `git`, and `openssl` for signing. The package uses only the Python standard library. Training also needs `torch`, `peft`, `transformers`, `bitsandbytes` and llama.cpp on the GPU host.

## Try it on the synthetic company

Run these from this folder:

```bash
STORE=$(mktemp -d)
python3 -m coldmemory compile --store "$STORE" --id demo --source obsidian:"$PWD/tests/fixtures/synthetic_company/engineering-vault"
python3 -m coldmemory ask --local-unsigned --store "$STORE" "Do we run RabbitMQ for the Harbor event queue?"
python3 -m coldmemory status --local-unsigned --store "$STORE"
```

The answer quotes the current NATS decision and says the RabbitMQ note is out of date.

## Serve a signed scope

Provision keys once on the signer. Keep the public-key copies used by the server outside the bundle store. The policy file contains a `mosaics` array. Each rule has an `entity` string and at least two distinct `facts` strings. Use the review and custody guidance in [THREAT_MODEL.md](THREAT_MODEL.md).

```bash
mkdir -m 700 scope-keys
python3 -m coldmemory.scope_keys scope-keys public private support
python3 -m coldmemory compile --store "$STORE" --scope public --id handbook \
  --source "notion:$REVIEWED_EXPORT" --sign-key scope-keys/public/sign.pem --policy "$RELEASE_POLICY"
python3 -m coldmemory.mcp_server --store "$STORE" --scope public --trust-key "public=$PUBLIC_TRUST_PEM"
```

Recompile legacy bundles from reviewed sources to migrate. Restart each client with its scope and independently provisioned trust key. The signed server withholds new and changed files until the next signed revision.

## Use your own notes

Keep the store outside every source folder and off shared drives. It must be a local folder you own with mode `0700`; on a shared mount owned by another user, `compile` refuses it. A `repo:` source must be a git checkout; use `obsidian:` for a plain folder of notes.

```bash
python3 -m coldmemory compile --store ~/.local/share/coldmemory --id work \
  --source obsidian:/path/to/vault --source notion:/path/to/export --source repo:/path/to/repo
python3 -m coldmemory.hooks_snippet claude-code --local-unsigned --store ~/.local/share/coldmemory
```

The second command prints the setup for one client. It never edits your settings.

| Client | Name to use | Where the output goes | Checked so far |
|---|---|---|---|
| Claude Code | `claude-code` | Run the printed command | Matches `claude mcp add-json --help` |
| T3 Code | `t3-code` | Pass the JSON to `t3_mcp_server_update` | Matches the tool's schema |
| Codex | `codex` | `~/.codex/config.toml` | Valid TOML |
| Cursor | `cursor` | `~/.cursor/mcp.json` | Valid JSON; location unconfirmed |
| Antigravity | `antigravity` | Its MCP config, under `mcpServers` | Valid JSON; location unconfirmed |

Tests start the server with the settings from all five snippets. **None has been tried inside its client.**

### MCP tools

| Tool | What it does |
|---|---|
| `memory_ask(query, cartridge="auto", max_words=180)` | Returns a short brief with exact sources |
| `memory_locate(topic, top_k=5)` | Returns paths and line numbers only |
| `memory_list_cartridges()` | Lists the bundles this server can read |
| `memory_status()` | Shows files added, changed or deleted since compile |
| `memory_record_note(title, decision, source_paths)` | Saves a note to a private queue for your approval |

The server uses stdio, so it opens no port. It connects to nothing unless you choose `--backend llama-server`, which accepts only `http://127.0.0.1:PORT`.

## How an answer is checked

1. Every question searches the files as they are now. Cited files are read again before the answer is returned.
2. **Verified Sources** are exact quotes with a path and line numbers. Out-of-date notes are replaced by the notes that supersede them.
3. With a model backend, recall runs even when the question shares no words with your notes. The files it names are suggestions: only indexed files are used, each is read from disk, and it is labelled `proposed by recall`.
4. **Synthesized Context** is the model's wording, kept separate from the sources. It is withheld if any of these is true:
   - The disk match is weak.
   - It cites nothing, or a cited file is missing, changed since compile or out of date without its replacement.
   - It contains a quotation or number that isn't in its cited files or related note titles.
5. Secrets are removed on the way in and again on the way out.

## Limitations

**Answers**
- These checks don't prove that the model's wording is right. A real number can still be attached to the wrong thing.
- "Weak match" means the quoted lines are real but may not answer the question. Expect it on some questions that do have an answer.
- Contradictions marked in a note (`superseded_by:`, `supersedes:`, "Replaced by", a stale `status:`) are always followed.
- Unmarked contradictions are caught only between strong matches whose titles share at least half their words, whose differing title words aren't in the question, and whose quoted lines name different numbers, number words or names. The note with the later date (`effective`, `decided`, `date`, `created`, `updated` or Notion's "Last edited time" property, else a year in the title) wins. Without two different dates, a note whose quote says the rule changed ("now", "changed", "no longer", "instead") wins. The older note's quote is left out and named as possibly out of date. If neither rule decides, both are quoted and flagged as a possible conflict. A later edit date is a heuristic, not proof of authority.
- `cartridge="auto"` picks the bundle with the best word match and tries the next only after "no match". Name the bundle if you know it. `memory_locate` doesn't use recall.

**Privacy**
- **If your agent runs in the cloud, its provider receives the returned brief,** including its quotes and paths.
- Redaction uses patterns. It can miss secrets written as ordinary words and unlabelled hex strings.
- `--scope` limits what one server process can read. It doesn't protect against other programs running as the same OS user. Use separate OS accounts for a real boundary.
- Deleting a note removes it from live answers, but not from trained weights or kept revisions. Build and train a clean bundle, then remove the old revisions.
- Folders are `0700` and files are `0600` on Linux. Windows doesn't enforce those modes.

## Train a private cartridge on a GPU host (not run yet)

Replace each `<...>` with your own value. Nothing below has been run.

**Before you start**
1. Check that no other job is using the GPU, and take whatever lock your GPU host uses. ColdMemory doesn't take one. The trainer stops if more than 3072 MiB of GPU memory is already in use.
2. Create the signing key once:

```bash
mkdir -p -m 700 ~/.config/coldmemory
(umask 077; set -o noclobber; openssl genpkey -algorithm ed25519 > ~/.config/coldmemory/signing-key.pem)
```

**Train `obsidian.cold` with one command.** This compiles the notes, sends redacted training text to `<YOUR_GPU_HOST>` over SSH, trains there, copies the adapter back and signs it. It doesn't make the cartridge live.

```bash
python3 -m coldmemory train --store ~/.local/share/coldmemory --id obsidian --source obsidian:<VAULT_PATH> --host <YOUR_GPU_HOST> --python '<REMOTE_PYTHON>' --model-dir '<QWEN3.5-9B_SNAPSHOT_DIR>' --base-gguf '<BASE_Q4_K_M.gguf>' --llama-source '<LLAMA_CPP_SOURCE_DIR>' --llama-server '<LLAMA_SERVER_BINARY>' --key ~/.config/coldmemory/signing-key.pem --creator owner
```

- **Do a synthetic run first.** Use the same command with `--id synthetic --source obsidian:"$PWD/tests/fixtures/synthetic_company/engineering-vault"`.
- **Preview the remote steps** by adding `--dry-run`. It contacts no other machine, but it does compile locally and may make that disk-only revision live.
- **For a repo cartridge,** use one `--source repo:<REPO_PATH>` for each repo.
- **Delete the remote data afterwards.** It stays in `coldmemory-<revision>` in the SSH home folder on `<YOUR_GPU_HOST>`, even if training fails.
- **The SSH command is quoted for `cmd.exe`** when the host is Windows. Windows doesn't enforce `0600`, so check the SSH home folder's access rules.
- **License:** cartridges are `private-local` with kind `memory` by default. Today's v2 hosts reject that value, so the cartridge can't be loaded by a v2 host by mistake. Pass `--license Apache-2.0` (or `MIT`, `BSD-2-Clause`, `BSD-3-Clause`) only for a cartridge you mean to share; it is then labelled `expert` and v2 hosts accept it.

**Serve it and compare**
1. Copy the trained revision's `obsidian.cold` folder to the server machine. Keep `<revision>/obsidian.cold/adapter.gguf` at the end of its path, because ColdMemory uses that to identify the revision.
2. Start llama-server with that adapter:

   ```text
   llama-server -m <base.gguf> -ngl 99 --host 127.0.0.1 --port 8090 --cache-ram 0 --lora-init-without-apply --lora <path>/<revision>/obsidian.cold/adapter.gguf
   ```

3. If the server is on another machine, open a tunnel: `ssh -N -L 127.0.0.1:8090:127.0.0.1:8090 <YOUR_GPU_HOST>`.
4. On sealed questions, compare three setups with the same brief length: the cartridge, the same model with the adapter off, and tuned hybrid search. The adapter-off and hybrid setups aren't built yet. Use copies of the store to keep the test away from your live bundle.
5. If the cartridge wins, make it live, then add `--backend llama-server --url http://127.0.0.1:8090` to the client's server arguments:

   ```bash
   python3 -m coldmemory activate --store ~/.local/share/coldmemory --id obsidian --revision <revision>
   ```

Run `activate` without `--revision` to go back to the previous live revision.

## Nightly updates

Run `compile` each night from your own scheduler. **ColdMemory doesn't install a schedule, continue training an existing LoRA or run the anchor-set drift check.** `train` always starts a new adapter.

- Live answers use edited files straight away, before the next compile.
- If the live revision is disk only, a new compile replaces it in one step.
- If the live revision has weights, the new one waits for `activate`. The text and weights always switch together.

Notes saved by agents go into training only after you approve them, and only while their sources stay unchanged. They are never Verified Sources, and disk search doesn't search them.

```bash
python3 -m coldmemory queue --store ~/.local/share/coldmemory --id work
python3 -m coldmemory approve --store ~/.local/share/coldmemory --id work <entry>
```

## Files and compatibility

```text
<store>/<id>/current.json                    live and previous revisions
<store>/<id>/queue.jsonl                     notes waiting for approval
<store>/<id>/<revision>/memory.json          base model, source hashes, build time, scope and file hashes
<store>/<id>/<revision>/graph.json           links, backlinks and compile-time file hashes
<store>/<id>/<revision>/{train,val}.jsonl    redacted training and validation rows
<store>/<id>/<revision>/SHA256SUMS
<store>/<id>/<revision>/<id>.cold/           signed five-file v2 cartridge, only after training
```

Private cartridges say `"kind": "memory"` and `"license": {"adapter": "private-local", "commercial_safe": false}`, and `LICENSE.txt` says not to share them. The v2 format doesn't know either value yet, so a v2 host refuses a private cartridge. A cartridge built with an open `--license` uses `expert` and passes the v2 check.

## Test and benchmark

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -rs -p no:cacheprovider tests
PYTHONDONTWRITEBYTECODE=1 python3 -m coldmemory.benchmark
PYTHONDONTWRITEBYTECODE=1 python3 -m coldmemory.bench_v1 [--out <DIR>]
sha256sum -c SHA256SUMS
```

- The tests need `pytest`. To run the optional v2 spec compatibility check, set `COLDMEMORY_V2_SPEC=<V2_SPEC_PATH>` (requires `cryptography`). `-rs` shows a skipped check.
- The benchmark measures which evidence reaches the agent. It doesn't grade LLM answers. Mock recall replays training rows, so it says nothing about how well trained weights work.
- All notes, repos and planted secrets in the tests are synthetic.
- `coldmemory.bench_v1` generates a 291-file synthetic company (about 44,700 tokens across two Obsidian vaults, a Notion export and two git repos) from a fixed seed. It scores Full context, naive BM25 RAG, a tuned hybrid and ColdMemory on 100 questions in four families (paraphrase multi-hop, marked and unmarked supersession, disk grounding after edits, and 20 planted canary secrets with 20 permitted controls), plus token cost measured across all 100. `--out` also writes the corpus, questions, results and `SHA256SUMS`. Results: [docs/bench-v1.md](docs/bench-v1.md). Answers quote absolute paths and the brief limit counts them, so the bench builds its corpus under `/tmp` when it is writable, ignoring `TMPDIR`. A fixed short prefix keeps the committed report reproducible on hosts with writable `/tmp`. Other temporary directory paths can change which evidence fits.
- When a long path would push evidence past the brief limit, citations become relative to a `Paths are relative to <dir>` line at the top of the answer.
- The disk backend scores 20/20 on paraphrase multi-hop. When a question names one note by its title, alias or metadata and that note only links to the facts, it follows wikilinks, backlinks and shared aliases, tags and entities for up to two hops, then quotes the best-matching live lines.
- When the matching line sits deep inside a long block, such as one key in a YAML map, the quote starts at that line instead of at the top of the block.
- Direct search checks strong matches for unmarked contradictions. For linked notes, the disk backend checks pairs whose shorter title contains only terms found in the longer title. On Bench v1, 1 of 4 ties and 1 of 4 wording-based changes go unflagged.

## Verify a checkout

```sh
python -m coldmemory --help
python -m pip install --no-compile -r requirements-test.txt
python -m pytest -q
```
