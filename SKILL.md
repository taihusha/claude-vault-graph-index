---
name: vault-graph-index
description: |
  Use the precompiled vault graph index for token-efficient vault queries.
  Load the index first to discover relevant notes via graph traversal or
  filtered search, then read only the specific sections needed — instead
  of loading full markdown files. Use when the user wants to find, navigate,
  explore, or understand relationships between notes in this vault.
---

# Vault Graph Index

## Concept

This vault's knowledge graph — notes, wikilinks, frontmatter, section headers —
has been precompiled into a compact JSON index (`vault_index.json`). Without
it, every query requires grep-searching raw markdown and loading full files
into context.

**Two-phase pattern**:
1. Load the index (one-time cost per session)
2. Use it to locate relevant notes, then read only those notes' specific sections

## When to use the index

| User intent | Use index? | Strategy |
|---|---|---|
| "Find notes about topic X" | **Yes** | Filter nodes by tag or H2 keyword |
| "How is note A connected to note B?" | **Yes** | Graph traversal via edges |
| "Show me all notes in this project" | **Yes** | Filter by `p` (PARA category) |
| "What are my orphan notes?" | **Yes** | Read `gr.orph` directly |
| "What links to this note?" | **Yes** | Filter `e` by `t` (backlinks) |
| "Read note X's full content" | **No** | Read the note directly |
| "What's in section Y of note X?" | **Maybe** | Index gives H2 titles; read note for body |

## Loading the index

The full index is at `vault_index.json` in this skill's directory. Load it with
the Read tool when the session needs vault exploration.

For domain-specific sessions, check if a sub-index exists first (see below).

### Compact schema quick reference

| Key | Meaning | Example |
|-----|---------|---------|
| `meta.nf` | Note count | `701` |
| `meta.nl` | Edge count | `877` |
| `n["path"].t` | Note type | `"project"`, `"area"` |
| `n["path"].s` | Status | `"active"`, `"draft"` |
| `n["path"].g` | Tags (array) | `["finance", "holdings"]` |
| `n["path"].h` | H2 titles (max 5) | `["核心原则", "建仓门槛"]` |
| `n["path"].o` | Outbound links | `["path/to/other.md"]` |
| `n["path"].p` | PARA category | `"20 Areas"` |
| `n["path"].b` | File size (bytes) | `4523` |
| `n["path"].m` | Last modified | `"2026-06-06T10:30:00Z"` |
| `e[].s` | Edge source path | |
| `e[].t` | Edge target path | |
| `e[].d` | Display text | |
| `gr.top` | Top 50 by in-degree | |
| `gr.orph` | Orphan notes (0 in, 0 out) | |
| `gr.cross` | Cross-PARA edges | |
| `gr.cl["tagname"]` | Notes by tag | |

Full schema: `references/schema.md`

## Query patterns

### Find notes by tag

1. Load the index
2. Read `gr.cl["tagname"]` for all notes with that tag
3. Read only the H2 sections relevant to the user's question

### Find notes by H2 keyword

1. Load the index
2. Scan `n` entries whose `h` array contains the keyword
3. Read the matching notes, focusing on the identified H2 section

### Find backlinks (what links to note X?)

1. Load the index
2. Filter `e` array: entries where `t == "path/to/X.md"`
3. The `s` field of each match is a note that links to X

### Graph traversal (A to B to C)

1. Load the index
2. Find edges where `s` = A (outbound from A)
3. For each target, find edges where `s` = that target
4. Repeat to desired depth
5. Read the discovered notes

### Find top-connected notes

Read `gr.top` — sorted by in-degree descending. These are the vault's hubs.

### Discover orphan notes

Read `gr.orph` — notes with zero inbound and zero outbound links. These may
need linking or archiving.

### Cross-PARA exploration

Read `gr.cross` — edges that cross PARA category boundaries. Useful for
finding unexpected connections between projects and areas.

### Find all notes in a PARA category

Filter `n` entries by `p == "10 Projects"` (or `"20 Areas"`, etc.).

## Domain-specific sessions (sub-indexes)

When the session is focused on a single domain, loading the full index wastes
tokens on irrelevant notes. Pre-built sub-indexes may exist for focused work.

**Check for sub-indexes**: Look for files named `vault_index__*.json` in this
skill's directory. Each is a filtered subgraph containing:
- All notes under a path prefix (core domain)
- Notes directly linked from core notes (1-hop neighbors)
- Recalculated graph aggregates for the subgraph

Use a sub-index when the session stays within one domain. Fall back to the
full index for cross-domain questions.

### Generating sub-indexes

```powershell
python scripts/build_vault_index.py --vault . \
  --filter "10 Projects/My Project" \
  --output vault_index__project.json
```

## Rebuilding the index

After creating, moving, renaming, or deleting notes:

```powershell
python scripts/build_vault_index.py --vault . --incremental
```

For a full rebuild:

```powershell
python scripts/build_vault_index.py --vault .
```

Convenience wrapper (auto-detects staleness):

```powershell
powershell scripts/update_index.ps1
```

### When to rebuild

- After creating, moving, or deleting notes
- After imports (bookmarks, captures)
- Weekly as part of vault maintenance
- Before a major exploration session

## Limitations

The index does NOT capture:
- Note body content (beyond H2 titles) — read the note directly
- Inline tags within body text (only frontmatter `tags:`)
- H3, H4, and deeper heading levels
- Embedded images, dataview queries, code blocks
- Block references (`[[...^blockid]]`) and embeds (`![[...]]`)

## Future-proofing

Run validation to check index consistency:

```powershell
python scripts/build_vault_index.py --vault . --validate
```

It reports new frontmatter keys, unresolved links, PARA category drift, and
broken edge targets. Run weekly or when vault conventions change.

If the vault grows past 10,000 notes or the index exceeds 1MB, consider
sharding by PARA category or switching to incremental loading.
