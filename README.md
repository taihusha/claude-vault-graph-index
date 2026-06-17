# Vault Graph Index

A **Claude Code skill** that builds a precompiled JSON graph index of your
Obsidian vault — reducing token consumption by 40–80% when Claude Code
explores your knowledge base.

Instead of grep-searching raw markdown and loading full files into context for
every query, Claude Code loads the index once (~200–500KB) and then reads only
the specific notes and sections it needs.

## How it works

```
Your vault (1000+ .md files)
        │
        ▼
build_vault_index.py ────► vault_index.json (~500KB)
        │                        │
        │    • frontmatter       │  • graph edges
        │    • wikilinks         │  • top-linked notes
        │    • H2 sections       │  • orphans
        │    • tags              │  • cross-domain edges
        │                        │  • tag clusters
        ▼                        ▼
                     Claude Code loads index
                     → finds relevant notes
                     → reads only needed sections
```

## Installation

```bash
# 1. Clone into your vault's Claude Code skills directory
cd your-vault/.claude/skills/
git clone https://github.com/weihongxu/claude-vault-graph-index.git vault-graph-index

# 2. Build the initial index
cd your-vault
python .claude/skills/vault-graph-index/scripts/build_vault_index.py --vault .
```

That's it. Claude Code will discover the skill on next launch.

## Usage

### Full index build

```powershell
python .claude/skills/vault-graph-index/scripts/build_vault_index.py --vault .
```

### Incremental update (only changed files)

```powershell
python .claude/skills/vault-graph-index/scripts/build_vault_index.py --vault . --incremental
```

### Convenience wrapper (auto-detects staleness)

```powershell
powershell .claude/skills/vault-graph-index/scripts/update_index.ps1
```

### Domain-specific sub-index (smaller, faster)

```powershell
# Extract only notes under a path prefix + their 1-hop neighbors
python .claude/skills/vault-graph-index/scripts/build_vault_index.py \
  --vault . \
  --filter "10 Projects/My Novel" \
  --output .claude/skills/vault-graph-index/vault_index__novel.json
```

### Validate index consistency

```powershell
python .claude/skills/vault-graph-index/scripts/build_vault_index.py --vault . --validate
```

## Index schema

The index is a single JSON file. See [references/schema.md](references/schema.md)
for the complete field reference.

Quick overview:

```json
{
  "meta": { "v": 1, "gen": "...", "nf": 701, "nl": 877, ... },
  "n": {
    "path/to/note.md": {
      "t": "project",     // type (from frontmatter)
      "s": "active",      // status
      "g": ["writing"],   // tags
      "h": ["## Section"],// H2 headers (max 5)
      "o": ["other.md"],  // outbound wikilinks
      "b": 4523,          // file size in bytes
      "m": "2026-...",    // last modified (ISO 8601)
      "p": "10 Projects"  // PARA category
    }
  },
  "e": [
    {"s": "a.md", "t": "b.md", "d": "display text"}
  ],
  "gr": {
    "top": [{"p": "Home.md", "i": 45, "o": 20}],
    "orph": ["lonely-note.md"],
    "cross": [{"s": "...", "t": "...", "sp": "10 Projects", "tp": "20 Areas"}],
    "cl": {"writing": ["note1.md", "note2.md"]}
  }
}
```

## What it indexes

| Element | Captured |
|---------|----------|
| Frontmatter: `type`, `status`, `tags`, `health`, `phase`, `created` | Yes |
| H2 section headers (first 5 per note) | Yes |
| Wikilinks (`[[target|display]]`) — resolved to `.md` paths | Yes |
| File metadata: size, modification time | Yes |
| PARA category (derived from path) | Yes |
| Backlinks (reverse edges) | Yes (computed from `e[]`) |
| Top-linked notes, orphans, cross-domain edges, tag clusters | Yes |
| Note body content (beyond H2) | No |
| H3+ heading levels | No |
| Block references (`[[...^id]]`), embeds (`![[...]]`) | No |
| Inline tags (only `tags:` frontmatter) | No |

## Excluded paths

The indexer skips:
- `.obsidian/`, `.git/`, `.codex/`, `.claude/`, `.agents/`, `.learnings/`
- `_assets/`, `node_modules/` (anywhere in tree)

## Token savings

| Session type | Without index | With index | Savings |
|---|---|---|---|
| Light (1–2 queries) | ~5K–15K tokens | ~10K–15K tokens | ~0% (fixed load cost) |
| Medium (3–5 queries) | ~20K–60K tokens | ~12K–20K tokens | **40–65%** |
| Heavy (6–10 queries) | ~50K–150K tokens | ~15K–30K tokens | **60–80%** |
| Graph traversal | unpredictable | O(edges) | **90%+** |

One medium-complexity session pays for the index build cost.

## Requirements

- Python 3.9+
- Obsidian vault with markdown files
- Claude Code (for the skill to be loaded)
- Windows / macOS / Linux (uses `pathlib`, cross-platform)

## How Claude Code uses it

The SKILL.md teaches Claude Code a two-phase pattern:

1. **Load** `vault_index.json` once per session
2. **Query** the index to locate relevant notes, then read only those sections

Concrete query patterns Claude Code learns:
- Find notes by tag → read `gr.cl["tagname"]`
- Find backlinks → filter `e[]` by target path
- Graph traversal → follow edges through `e[]`
- Discover orphans → read `gr.orph`
- Cross-domain exploration → read `gr.cross`

## Comparison with Obsidian's built-in graph

| | Obsidian Graph | Vault Graph Index |
|---|---|---|
| Purpose | Visual exploration | Token-efficient LLM context |
| Format | In-memory, not exported | JSON file, human-readable |
| Queryable | Click-based UI | Programmatic (tag filter, path traversal) |
| Cross-session | Rebuilt each launch | Persisted, prompt-cache friendly |
| Domain sub-index | No | Yes (`--filter`) |
| Backlinks API | Via Obsidian plugin API | Direct edge filtering |

## Limitations

- Does not index note body content — read the `.md` file directly for that
- Wikilinks must resolve to existing `.md` files
- Best suited for PARA-organized vaults (adaptable to flat vaults)
- Requires periodic rebuild after significant editing sessions

## License

MIT
