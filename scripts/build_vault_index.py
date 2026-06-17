#!/usr/bin/env python3
"""Build a compact JSON graph index of an Obsidian vault.

Walks the vault, parsing frontmatter, wikilinks, H2 headers, and file metadata,
then writes a single vault_index.json that Claude Code can load as a lightweight
map instead of reading full markdown files.

Usage:
    python build_vault_index.py --vault <path>
    python build_vault_index.py --vault <path> --incremental
    python build_vault_index.py --vault <path> --validate
    python build_vault_index.py --vault <path> --output custom/path.json
"""

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

# --- Constants ---

EXCLUDE_TOP_DIRS = {
    ".obsidian", ".git", ".codex", ".claude", ".agents",
    ".learnings", ".skill-staging", ".trash",
}

EXCLUDE_SUB_DIRS = {"_assets", "node_modules"}

PARA_MAP = {
    "00 Inbox": "00 Inbox",
    "10 Projects": "10 Projects",
    "20 Areas": "20 Areas",
    "30 Resources": "30 Resources",
    "40 Daily": "40 Daily",
    "80 Templates": "80 Templates",
    "90 Archive": "90 Archive",
}

# Regex patterns (compiled once)
FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---", re.DOTALL)
H2_RE = re.compile(r"^## (.+)$", re.MULTILINE)
WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]+)?\]\]")
TAG_INLINE_RE = re.compile(r"^tags:\s*\[(.*?)\]", re.MULTILINE)
TAG_LIST_ITEM_RE = re.compile(r"^\s*-\s+(.+)$", re.MULTILINE)


# --- Helpers ---

def relative_path(full_path: Path, vault: Path) -> str:
    """Return forward-slash vault-relative path."""
    return full_path.relative_to(vault).as_posix()


def para_category(rel: str) -> str:
    """Derive PARA category from path prefix."""
    parts = rel.split("/")
    top = parts[0] if parts else ""
    return PARA_MAP.get(top, "other")


def parse_frontmatter(text: str) -> dict:
    """Extract flat key:value pairs from YAML frontmatter block."""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}
    result = {}
    for line in match.group(1).splitlines():
        # Skip empty, comments, list items, nested structures
        if not line.strip() or line.startswith("#"):
            continue
        if ":" not in line or line.startswith((" ", "-")):
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key:
            continue
        result[key] = value
    return result


def parse_tags(text: str) -> list[str]:
    """Extract tags from frontmatter, handling inline and list formats."""
    # Try inline: tags: [a, b, c]
    match = TAG_INLINE_RE.search(text)
    if match:
        raw = match.group(1)
        return [t.strip().strip('"').strip("'") for t in raw.split(",") if t.strip()]

    # Try list: tags:\n  - a\n  - b
    fm_match = FRONTMATTER_RE.match(text)
    if not fm_match:
        return []
    fm_body = fm_match.group(1)
    in_tags = False
    tags = []
    for line in fm_body.splitlines():
        if line.startswith("tags:"):
            in_tags = True
            # Check if value is on the same line
            val = line.split(":", 1)[1].strip()
            if val and val.startswith("[") and val.endswith("]"):
                raw = val.strip("[]")
                return [t.strip().strip('"').strip("'") for t in raw.split(",") if t.strip()]
            continue
        if in_tags:
            if line.startswith("- "):
                tags.append(line.strip("- ").strip().strip('"').strip("'"))
            elif line.strip() and not line.startswith(" ") and ":" in line:
                break  # Next frontmatter key
            elif not line.strip():
                continue
            elif not line.startswith((" ", "-")):
                in_tags = False
    return tags


def parse_h2s(text: str, limit: int = 5) -> list[str]:
    """Extract first N H2 section titles."""
    matches = H2_RE.findall(text)
    return matches[:limit]


def resolve_link_target(target: str, source_dir: Path, vault: Path) -> str | None:
    """Resolve a wikilink target to a vault-relative path that exists on disk.

    Returns the resolved path (with .md extension) or None if unresolvable.
    """
    target = target.strip()
    if not target:
        return None

    # Candidates to try in order
    candidates = []

    if "/" in target:
        # Full path — may or may not have .md
        if target.endswith(".md"):
            candidates.append(Path(target))
        else:
            candidates.append(Path(target + ".md"))
            candidates.append(Path(target))  # fallback: bare path
    else:
        # Bare name
        candidates.append(source_dir / (target + ".md"))
        candidates.append(Path(target + ".md"))  # vault root
        candidates.append(source_dir / target)  # without .md
        candidates.append(Path(target))  # vault root without .md

    for c in candidates:
        if (vault / c).exists() and (vault / c).is_file():
            return c.as_posix()

    return None


def parse_wikilinks(text: str, source_file: str, vault: Path) -> tuple[list[str], list[str], dict[str, str]]:
    """Extract wikilink targets and resolve to full paths.

    Returns (resolved_targets, unresolved_targets, target_to_display).
    """
    raw_links = WIKILINK_RE.findall(text)
    resolved = []
    unresolved = []
    target_to_display = {}

    source_dir = Path(source_file).parent

    for raw in raw_links:
        target = raw.strip()
        if not target:
            continue

        # Extract display text
        display = target
        if "|" in target:
            target, display = target.split("|", 1)
            target = target.strip()
            display = display.strip()

        resolved_path = resolve_link_target(target, source_dir, vault)
        if resolved_path:
            if resolved_path not in resolved:
                resolved.append(resolved_path)
            target_to_display[resolved_path] = display
        else:
            unresolved.append(target)

    return resolved, unresolved, target_to_display


def should_skip(rel: str) -> bool:
    """Check if a relative path should be excluded from indexing."""
    parts = rel.split("/")
    if not parts:
        return True
    top = parts[0]
    if top in EXCLUDE_TOP_DIRS:
        return True
    for part in parts:
        if part in EXCLUDE_SUB_DIRS:
            return True
    return False


# --- Core ---

def build_index(vault: Path, incremental: bool = False, existing_index: dict | None = None):
    """Build the full vault index.

    Returns (index_dict, warnings_list).
    """
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    warnings = []
    nodes = {}
    edges = []
    all_frontmatter_keys = Counter()
    all_tags = Counter()
    unresolved_links = []

    # Determine which files to process
    if incremental and existing_index:
        gen_time = existing_index.get("meta", {}).get("gen", "")
        if gen_time:
            try:
                gen_dt = datetime.fromisoformat(gen_time)
            except ValueError:
                gen_dt = None
        else:
            gen_dt = None

    # Walk vault
    content_files: list[Path] = []
    for md_file in sorted(vault.rglob("*.md")):
        rel = relative_path(md_file, vault)
        if should_skip(rel):
            continue

        if incremental and gen_dt:
            mtime = md_file.stat().st_mtime
            mtime_dt = datetime.fromtimestamp(mtime, tz=timezone.utc)
            if mtime_dt <= gen_dt and rel in existing_index.get("n", {}):
                # File unchanged, carry over from existing index
                continue

        content_files.append(md_file)

    # If incremental and no files changed, return existing index as-is
    if incremental and existing_index and not content_files:
        return existing_index, warnings

    # Process files (use existing nodes as base for incremental)
    if incremental and existing_index:
        nodes = dict(existing_index.get("n", {}))
        # Remove deleted files
        existing_paths = set(nodes.keys())
        current_paths = set()
        for md_file in vault.rglob("*.md"):
            rel = relative_path(md_file, vault)
            if not should_skip(rel):
                current_paths.add(rel)
        for deleted in existing_paths - current_paths:
            del nodes[deleted]
        # Carry over unresolved from existing
        unresolved_links = list(existing_index.get("meta", {}).get("ul", []))

    total_bytes = 0
    new_or_changed = []

    for md_file in content_files:
        rel = relative_path(md_file, vault)
        new_or_changed.append(rel)

        try:
            text = md_file.read_text(encoding="utf-8-sig")
        except (UnicodeDecodeError, PermissionError) as e:
            warnings.append(f"SKIP cannot read: {rel} — {e}")
            continue

        # Frontmatter
        fm = parse_frontmatter(text)
        for k in fm:
            if k not in ("tags",):
                all_frontmatter_keys[k] += 1

        # Tags
        tags = parse_tags(text)
        for tag in tags:
            all_tags[tag] += 1

        # H2s
        h2s = parse_h2s(text)

        # Wikilinks
        resolved, unresolved, target_to_display = parse_wikilinks(text, rel, vault)
        for u in unresolved:
            unresolved_links.append(u)

        # File metadata
        stat = md_file.stat()
        size = stat.st_size
        total_bytes += size
        modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        # PARA
        para = para_category(rel)

        # Build node
        node = {
            "b": size,
            "m": modified,
            "p": para,
        }

        if fm.get("type"):
            node["t"] = fm["type"]
        if fm.get("status"):
            node["s"] = fm["status"]
        if fm.get("health"):
            node["h2"] = fm["health"]  # will be overwritten by h2s below — use 'hl'
        if fm.get("phase"):
            node["ph"] = fm["phase"]
        if fm.get("created"):
            node["c"] = fm["created"]

        if h2s:
            node["h"] = h2s
        if tags:
            node["g"] = tags
        if resolved:
            node["o"] = resolved

        nodes[rel] = node

        # Build edges
        for target_path in resolved:
            display = target_to_display.get(target_path, target_path.split("/")[-1].replace(".md", ""))
            edges.append({
                "s": rel,
                "t": target_path,
                "d": display,
            })

    # --- Graph aggregates ---

    # In-link counts
    inlink_counts = Counter()
    for edge in edges:
        inlink_counts[edge["t"]] += 1

    # Top-linked notes (by in-degree)
    top_linked = []
    for note_path, node in nodes.items():
        in_deg = inlink_counts.get(note_path, 0)
        out_deg = len(node.get("o", []))
        if in_deg > 0 or out_deg > 0:
            top_linked.append({
                "p": note_path,
                "i": in_deg,
                "o": out_deg,
            })
    top_linked.sort(key=lambda x: (-x["i"], -x["o"]))
    top_linked = top_linked[:50]  # Keep top 50

    # Orphans (zero in-links and zero out-links)
    orphans = []
    for note_path, node in nodes.items():
        in_deg = inlink_counts.get(note_path, 0)
        out_deg = len(node.get("o", []))
        if in_deg == 0 and out_deg == 0:
            orphans.append(note_path)

    # Cross-PARA edges
    cross_edges = []
    for edge in edges:
        s_para = nodes.get(edge["s"], {}).get("p", "other")
        t_para = nodes.get(edge["t"], {}).get("p", "other")
        if s_para != t_para:
            cross_edges.append({
                "s": edge["s"],
                "t": edge["t"],
                "sp": s_para,
                "tp": t_para,
            })

    # Tag clusters
    tag_clusters = {}
    for tag, _ in all_tags.most_common(30):
        tag_clusters[tag] = [
            p for p, n in nodes.items()
            if tag in n.get("g", [])
        ]

    # --- Assemble index ---

    # Consolidate warnings from existing incremental
    if incremental and existing_index:
        existing_warnings = existing_index.get("meta", {}).get("warnings", [])
        warnings = existing_warnings + warnings

    index = {
        "meta": {
            "v": 1,
            "gen": now_utc,
            "root": vault.as_posix(),
            "nf": len(nodes),
            "nl": len(edges),
            "ns": total_bytes if not incremental else total_bytes + existing_index.get("meta", {}).get("ns", 0),
            "fks": sorted(all_frontmatter_keys.keys()),
            "ul": len(unresolved_links),
            "warnings": warnings[-100:],  # Keep last 100 warnings
        },
        "n": nodes,
        "e": edges,
        "gr": {
            "top": top_linked,
            "orph": orphans,
            "cross": cross_edges[:200],  # Keep top 200 cross-edges
            "cl": tag_clusters,
        },
    }

    return index, warnings


def filter_subgraph(index: dict, prefix: str) -> dict:
    """Extract a domain-specific sub-index from the full index.

    Keeps:
      - All notes whose path starts with `prefix` (core domain)
      - All notes directly linked FROM core notes (1-hop neighbors)
      - All edges between kept nodes

    Recalculates graph aggregates for the subgraph.
    Requires an existing full index (does not re-parse files).
    """
    nodes = index.get("n", {})
    edges = index.get("e", [])

    # Step 1: identify core notes (match prefix)
    core_paths = {p for p in nodes if p.startswith(prefix)}

    if not core_paths:
        print(f"WARNING: no notes match prefix '{prefix}'")
        return _empty_subindex(index, prefix)

    # Step 2: 1-hop neighbors (targets of core notes' outlinks)
    neighbor_paths = set()
    for edge in edges:
        if edge["s"] in core_paths and edge["t"] in nodes:
            neighbor_paths.add(edge["t"])

    # Step 3: union = core + neighbors (excluding nodes that are already core)
    kept_paths = core_paths | neighbor_paths

    # Step 4: filter nodes and edges
    sub_nodes = {p: nodes[p] for p in kept_paths}
    sub_edges = [e for e in edges if e["s"] in kept_paths and e["t"] in kept_paths]

    # Step 5: recalculate graph aggregates
    inlink_counts = Counter()
    for edge in sub_edges:
        inlink_counts[edge["t"]] += 1

    top_linked = []
    for note_path, node in sub_nodes.items():
        in_deg = inlink_counts.get(note_path, 0)
        out_deg = len(node.get("o", []))
        if in_deg > 0 or out_deg > 0:
            top_linked.append({"p": note_path, "i": in_deg, "o": out_deg})
    top_linked.sort(key=lambda x: (-x["i"], -x["o"]))
    top_linked = top_linked[:50]

    orphans = []
    for note_path, node in sub_nodes.items():
        in_deg = inlink_counts.get(note_path, 0)
        out_deg = len(node.get("o", []))
        if in_deg == 0 and out_deg == 0:
            orphans.append(note_path)

    cross_edges = []
    for edge in sub_edges:
        sp = sub_nodes.get(edge["s"], {}).get("p", "other")
        tp = sub_nodes.get(edge["t"], {}).get("p", "other")
        if sp != tp:
            cross_edges.append({"s": edge["s"], "t": edge["t"], "sp": sp, "tp": tp})

    all_tags = Counter()
    for node in sub_nodes.values():
        for tag in node.get("g", []):
            all_tags[tag] += 1

    tag_clusters = {}
    for tag, _ in all_tags.most_common(30):
        tag_clusters[tag] = [p for p, n in sub_nodes.items() if tag in n.get("g", [])]

    total_bytes = sum(n.get("b", 0) for n in sub_nodes.values())

    # Count unresolved links within subgraph
    ul_count = 0
    for node in sub_nodes.values():
        for link in node.get("o", []):
            if link not in kept_paths:
                ul_count += 1

    return {
        "meta": {
            "v": index["meta"]["v"],
            "gen": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "root": index["meta"]["root"],
            "nf": len(sub_nodes),
            "nl": len(sub_edges),
            "ns": total_bytes,
            "fks": index["meta"].get("fks", []),
            "ul": ul_count,
            "filter": prefix,
            "source": "filtered from full index",
            "warnings": [],
        },
        "n": sub_nodes,
        "e": sub_edges,
        "gr": {
            "top": top_linked,
            "orph": orphans,
            "cross": cross_edges[:200],
            "cl": tag_clusters,
        },
    }


def _empty_subindex(index: dict, prefix: str) -> dict:
    """Return a minimal valid sub-index when no notes match."""
    return {
        "meta": {
            "v": index["meta"]["v"],
            "gen": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "root": index["meta"]["root"],
            "nf": 0, "nl": 0, "ns": 0,
            "fks": index["meta"].get("fks", []),
            "ul": 0,
            "filter": prefix,
            "source": "filtered from full index (empty)",
            "warnings": [f"No notes match prefix: {prefix}"],
        },
        "n": {}, "e": [],
        "gr": {"top": [], "orph": [], "cross": [], "cl": {}},
    }


def validate_index(index: dict) -> list[str]:
    """Validate index consistency. Returns list of issues found."""
    issues = []
    nodes = index.get("n", {})
    edges = index.get("e", [])
    meta = index.get("meta", {})

    # File count check
    if meta.get("nf") != len(nodes):
        issues.append(f"meta.nf={meta.get('nf')} != actual nodes={len(nodes)}")

    # Edge count check
    if meta.get("nl") != len(edges):
        issues.append(f"meta.nl={meta.get('nl')} != actual edges={len(edges)}")

    # Check all edge targets exist as nodes
    target_set = set(nodes.keys())
    missing_targets = set()
    for edge in edges:
        if edge["t"] not in target_set:
            missing_targets.add(edge["t"])
    if missing_targets:
        issues.append(f"{len(missing_targets)} edge targets not in nodes: {sorted(missing_targets)[:10]}...")

    # Check all edge sources exist as nodes
    source_set = set(nodes.keys())
    missing_sources = set()
    for edge in edges:
        if edge["s"] not in source_set:
            missing_sources.add(edge["s"])
    if missing_sources:
        issues.append(f"{len(missing_sources)} edge sources not in nodes")

    # Orphan consistency
    orphans = set(index.get("gr", {}).get("orph", []))
    inlink_set = set()
    outlink_set = set()
    for edge in edges:
        inlink_set.add(edge["t"])
    for note_path, node in nodes.items():
        if node.get("o"):
            outlink_set.add(note_path)
    for note_path in nodes:
        is_orphan = note_path not in inlink_set and note_path not in outlink_set
        if is_orphan and note_path not in orphans:
            issues.append(f"Note {note_path} is orphan but not in gr.orph")
        if not is_orphan and note_path in orphans:
            issues.append(f"Note {note_path} is in gr.orph but has links")

    return issues


# --- CLI ---

def main():
    parser = argparse.ArgumentParser(description="Build Obsidian vault graph index")
    parser.add_argument("--vault", required=True, help="Path to Obsidian vault root")
    parser.add_argument("--incremental", action="store_true", help="Incremental update (only changed files)")
    parser.add_argument("--validate", action="store_true", help="Validate existing index without rebuilding")
    parser.add_argument("--output", default=None, help="Output path for index JSON (default: <vault>/.claude/skills/vault-graph-index/vault_index.json)")
    parser.add_argument("--filter", default=None, metavar="PREFIX",
                        help="Extract domain sub-index from existing full index (e.g. '10 Projects/小说创作')")
    parser.add_argument("--quiet", action="store_true", help="Suppress progress output")
    args = parser.parse_args()

    vault = Path(args.vault).resolve()
    if not vault.is_dir():
        print(f"ERROR: vault path does not exist: {vault}", file=sys.stderr)
        sys.exit(1)

    # Determine output path
    if args.output:
        output_path = Path(args.output)
    else:
        output_path = vault / ".claude" / "skills" / "vault-graph-index" / "vault_index.json"

    # Load existing index for incremental or validate
    existing_index = None
    if (args.incremental or args.validate) and output_path.exists():
        try:
            existing_index = json.loads(output_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            if not args.quiet:
                print(f"WARNING: cannot read existing index: {e}")
            if args.incremental:
                if not args.quiet:
                    print("Falling back to full build.")
            if args.validate:
                print(f"ERROR: cannot validate — existing index is unreadable: {e}", file=sys.stderr)
                sys.exit(1)

    # Filter mode — extract sub-index from existing full index
    if args.filter:
        # Load full index
        full_index_path = output_path if not args.output else (
            vault / ".claude" / "skills" / "vault-graph-index" / "vault_index.json"
        )
        # If --output is specified, full index is at default location; else use the --output as the sub-index output
        if args.output:
            sub_output_path = Path(args.output)
        else:
            # Default: alongside full index with filter suffix
            safe_name = args.filter.replace("/", "_").replace(" ", "-").replace("\\", "_")
            sub_output_path = vault / ".claude" / "skills" / "vault-graph-index" / f"vault_index__{safe_name}.json"

        if not full_index_path.exists():
            print(f"ERROR: full index not found at {full_index_path}. Run a full build first.", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Loading full index: {full_index_path}")
        full_index = json.loads(full_index_path.read_text(encoding="utf-8"))

        if not args.quiet:
            print(f"Extracting subgraph for: {args.filter}")
        sub_index = filter_subgraph(full_index, args.filter)

        sub_output_path.parent.mkdir(parents=True, exist_ok=True)
        json_text = json.dumps(sub_index, ensure_ascii=False, separators=(",", ":"))
        sub_output_path.write_text(json_text, encoding="utf-8")

        if not args.quiet:
            file_size = sub_output_path.stat().st_size
            neighbor_count = sub_index["meta"]["nf"] - len(
                [p for p in sub_index["n"] if p.startswith(args.filter)]
            )
            print(f"Sub-index written: {sub_output_path}")
            print(f"  Core notes (match '{args.filter}'): {sub_index['meta']['nf'] - neighbor_count}")
            print(f"  Neighbor notes (1-hop): {neighbor_count}")
            print(f"  Total notes: {sub_index['meta']['nf']}")
            print(f"  Edges: {sub_index['meta']['nl']}")
            print(f"  Size: {file_size:,} bytes ({file_size/1024:.1f} KB)")
        sys.exit(0)

    # Validate mode
    if args.validate:
        if existing_index is None:
            print("ERROR: no existing index to validate", file=sys.stderr)
            sys.exit(1)
        issues = validate_index(existing_index)
        if issues:
            print(f"VALIDATION FAILED — {len(issues)} issue(s):")
            for issue in issues:
                print(f"  - {issue}")
            sys.exit(1)
        else:
            print("VALIDATION PASSED — index is consistent.")
            sys.exit(0)

    # Build
    if not args.quiet:
        mode = "incremental" if args.incremental else "full"
        print(f"Building {mode} index for vault: {vault}")
        if args.incremental and existing_index:
            print(f"  Existing index gen: {existing_index['meta']['gen']}")

    index, warnings = build_index(vault, incremental=args.incremental, existing_index=existing_index)

    # If too many files changed, recommend full rebuild
    if args.incremental and existing_index:
        changed_count = len(index["n"]) - len(existing_index.get("n", {}))
        if abs(changed_count) > 200:
            print(f"WARNING: {abs(changed_count)} files changed. Consider a full rebuild.")

    # Write output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    json_text = json.dumps(index, ensure_ascii=False, separators=(",", ":"))
    output_path.write_text(json_text, encoding="utf-8")

    if not args.quiet:
        file_size = output_path.stat().st_size
        print(f"Index written: {output_path}")
        print(f"  Notes: {index['meta']['nf']}")
        print(f"  Edges: {index['meta']['nl']}")
        print(f"  Orphans: {len(index['gr']['orph'])}")
        print(f"  Unresolved links: {index['meta']['ul']}")
        print(f"  Size: {file_size:,} bytes ({file_size/1024:.1f} KB)")
        if warnings:
            print(f"  Warnings: {len(warnings)} (last 5 shown)")
            for w in warnings[-5:]:
                print(f"    - {w}")


if __name__ == "__main__":
    main()
