#!/usr/bin/env python3
"""Check skill visibility through the local CLIs in a trusted workspace."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys


def invoke(argv, cwd, timeout, message=None):
    data = "" if message is None else json.dumps(message) + "\n"
    result = subprocess.run(argv, input=data, cwd=cwd, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        # Diagnostics may include private configuration, prompts or account data.
        raise ValueError(f"{argv[0]} exited with {result.returncode}")
    return result.stdout


def response(lines, kind, key, value):
    for line in lines.splitlines():
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict) or record.get("type") != kind:
            continue
        reply = record["response"] if kind == "control_response" else record
        if reply.get(key) == value:
            return reply
    raise ValueError("missing initialization response")


def claude(cwd, timeout):
    data = invoke(["claude", "--print", "--input-format", "stream-json",
                   "--output-format", "stream-json", "--verbose", "--no-session-persistence"],
                  cwd, timeout, {"type": "control_request", "request_id": "inventory",
                                 "request": {"subtype": "initialize"}})
    reply = response(data, "control_response", "request_id", "inventory")
    commands = reply["response"]["commands"]
    # Claude exposes the command scope, but no authoritative file path.
    return [(item["name"], None, item.get("source", "command")) for item in commands]


def codex(cwd, timeout):
    messages = json.loads(invoke(["codex", "debug", "prompt-input", "inventory"], cwd, timeout))
    for msg in messages:
        if msg.get("role") != "developer":
            continue
        for block in msg.get("content", []):
            text = block.get("text", "")
            if not text.startswith("<skills_instructions>"):
                continue
            roots = dict(re.findall(r"^- `(r\d+)` = `([^`]+)`$", text, re.MULTILINE))
            items = []
            for line in text.splitlines():
                entry = re.fullmatch(r"- (.+?): .*?\(file: (.+/SKILL\.md)\)", line)
                if not entry:
                    continue
                name, raw = entry.groups()
                alias, _, tail = raw.partition("/")
                if alias in roots:
                    raw = str(Path(roots[alias]) / tail)
                if not Path(raw).is_absolute():
                    raise ValueError("unresolved Codex skill root")
                items.append((name, raw, "prompt"))
            if items:
                return items
    raise ValueError("no supported Codex skill list in the prompt")


def agy(cwd, timeout):
    data = json.loads(invoke(["agy", "-p", "/skills", "--output-format", "json"], cwd, timeout))
    if data["status"] != "SUCCESS" or data["command"]["name"] != "skills" or data.get("num_turns", 0):
        raise ValueError("unexpected agy /skills response")
    return [(i["name"], i["path"], "builtin" if i.get("builtin") else "skill")
            for i in data["command"]["data"]["skills"]]


def pi(cwd, timeout):
    data = invoke(["pi", "--mode", "rpc", "--no-session"], cwd, timeout,
                  {"type": "get_commands", "id": "inventory"})
    reply = response(data, "response", "id", "inventory")
    if not reply["success"]:
        raise ValueError("pi get_commands failed")
    return [(i["name"].removeprefix("skill:"), i.get("sourceInfo", {}).get("path"), "skill")
            for i in reply["data"]["commands"] if i["name"].startswith("skill:")]


CLIENTS = {"claude": claude, "codex": codex, "agy": agy, "pi": pi}


def check(client, opts):
    try:
        entries = CLIENTS[client](opts.cwd, opts.timeout)
        rows = []
        for name in opts.skills:
            matches = []
            for key, path, source in entries:
                if name != key:
                    continue
                item = {"source": source}
                if path:
                    file = opts.cwd / path
                    item.update(path=str(file), resolved=str(file.resolve()), exists=file.is_file())
                matches.append(item)
            status = "visible"
            if not matches:
                status = "missing"
            elif len(matches) > 1:
                status = "duplicate"
            elif matches[0].get("exists") is False:
                status = "broken"
            elif opts.expect:
                if "resolved" not in matches[0]:
                    status = "unknown-source"
                elif matches[0]["resolved"] != str(opts.expect):
                    status = "different"
                else:
                    status = "matched"
            rows.append(dict(client=client, skill=name, status=status, matches=matches))
        return rows
    except subprocess.TimeoutExpired:
        reason = f"timed out after {opts.timeout}s"
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
    except (KeyError, TypeError, AttributeError, IndexError, json.JSONDecodeError):
        reason = "unsupported client response"
    except (ValueError, RuntimeError) as exc:
        reason = str(exc)
    return [dict(client=client, status="error", error=reason)]


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  agent-skill-check verify-impact
  agent-skill-check --client agy --cwd ~ --expect ~/.gemini/config/skills/example example
  agent-skill-check --client pi --client codex --json verify-impact""")
    parser.add_argument("skills", nargs="*", help="exact names (default: verify-impact)")
    parser.add_argument("--client", action="append", choices=CLIENTS, help="repeat to select clients")
    parser.add_argument("--cwd", type=Path, default=Path.cwd(), help="trusted workspace")
    parser.add_argument("--timeout", type=int, default=30, help="seconds per client")
    parser.add_argument("--expect", type=Path, help="compare a single skill with this directory or SKILL.md")
    parser.add_argument("--json", action="store_true", help="emit only the selected results as JSON")
    opts = parser.parse_args()
    opts.skills = list(dict.fromkeys(opts.skills or ["verify-impact"]))
    opts.cwd = opts.cwd.expanduser().resolve()
    if not opts.cwd.is_dir() or opts.timeout <= 0:
        parser.error("use an existing --cwd and a positive --timeout")
    if opts.expect:
        opts.expect = opts.expect.expanduser().resolve()
        if opts.expect.is_dir():
            opts.expect = (opts.expect / "SKILL.md").resolve()
        if len(opts.skills) != 1 or not opts.expect.is_file() or opts.expect.name != "SKILL.md":
            parser.error("--expect requires one skill and an existing skill directory or SKILL.md")
    clients = list(dict.fromkeys(opts.client or CLIENTS))
    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        batches = pool.map(lambda client: check(client, opts), clients)
        rows = [row for batch in batches for row in batch]
    if opts.json:
        print(json.dumps(rows, ensure_ascii=False))
    else:
        for row in rows:
            detail = row.get("error") or ", ".join(
                item.get("resolved", item["source"]) for item in row.get("matches", []))
            print(f"{row['client']:6} {row.get('skill', '-'):22} {row['status']:14} {detail}".rstrip())
    statuses = {row["status"] for row in rows}
    if statuses & {"error", "unknown-source"}:
        return 2
    return int(bool(statuses - {"visible", "matched"}))


if __name__ == "__main__":
    sys.exit(main())
