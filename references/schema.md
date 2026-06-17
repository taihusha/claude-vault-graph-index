# Vault Graph Index — Schema Reference

## Top-level structure

```json
{
  "meta": { ... },
  "n": { ... },
  "e": [ ... ],
  "gr": { ... }
}
```

## `meta` — Metadata

| Key | Type | Description |
|-----|------|-------------|
| `v` | int | Schema version (currently `1`) |
| `gen` | string | ISO 8601 UTC timestamp of index generation |
| `root` | string | Vault root path (POSIX, forward-slash) |
| `nf` | int | Number of indexed notes |
| `nl` | int | Number of edges (wikilinks) |
| `ns` | int | Total bytes of all indexed `.md` files |
| `fks` | string[] | All observed frontmatter keys (sorted) |
| `ul` | int | Count of unresolved wikilinks |
| `warnings` | string[] | Indexer warnings (last 100, newest last) |

## `n` — Nodes (keyed by vault-relative path)

```json
"20 Areas/投资理财/02 投资框架/仓位管理.md": {
  "t": "finance-note",       // type (from frontmatter, optional)
  "s": "draft",               // status (from frontmatter, optional)
  "g": ["finance", "position-sizing"],  // tags (optional)
  "h": ["核心原则", "建仓门槛"],        // H2 headers (max 5, optional)
  "o": ["20 Areas/.../完整投资体系核心总结.md"],  // outbound wikilinks (optional)
  "b": 4523,                  // file size in bytes
  "m": "2026-06-06T10:30:00Z",  // last modified (ISO 8601 UTC)
  "p": "20 Areas",            // PARA category
  "c": "2026-01-15",          // created date (from frontmatter, optional)
  "ph": "初稿创作",            // phase (from frontmatter, optional)
  "hl": "正常"                // health (from frontmatter, optional)
}
```

### Node field reference

| Key | Type | Source | Required | Description |
|-----|------|--------|----------|-------------|
| `t` | string | frontmatter `type` | no | Note type (e.g. `project`, `area`, `reading-concept-card`) |
| `s` | string | frontmatter `status` | no | Note status (e.g. `active`, `draft`, `archived`) |
| `g` | string[] | frontmatter `tags` | no | Tags (both inline `[a,b]` and list formats supported) |
| `h` | string[] | `## headers` | no | First 5 H2 section titles |
| `o` | string[] | `[[wikilinks]]` | no | Resolved outbound link targets (vault-relative, `.md` extension) |
| `b` | int | `os.stat()` | yes | File size in bytes |
| `m` | string | `os.stat()` | yes | Last modified timestamp (ISO 8601 UTC) |
| `p` | string | path prefix | yes | PARA category (`00 Inbox`, `10 Projects`, `20 Areas`, `30 Resources`, `40 Daily`, `80 Templates`, `90 Archive`, `other`) |
| `c` | string | frontmatter `created` | no | Creation date |
| `ph` | string | frontmatter `phase` | no | Project/note phase |
| `hl` | string | frontmatter `health` | no | Health indicator |

## `e` — Edges

```json
{"s": "10 Projects/小说创作/核心设定.md", "t": "20 Areas/投资理财/仓位管理.md", "d": "仓位管理"}
```

| Key | Type | Description |
|-----|------|-------------|
| `s` | string | Source note path (vault-relative) |
| `t` | string | Target note path (vault-relative, resolved to `.md`) |
| `d` | string | Display text from wikilink (`[[target|display]]`) |

## `gr` — Graph Aggregates

### `gr.top` — Top-linked notes

```json
{"p": "Home.md", "i": 45, "o": 20}
```

Top 50 notes by in-degree. `i` = inbound links, `o` = outbound links.

### `gr.orph` — Orphan notes

```json
["path/to/orphan.md", ...]
```

Notes with zero inbound AND zero outbound links.

### `gr.cross` — Cross-PARA edges

```json
{"s": "10 Projects/.../note.md", "t": "20 Areas/.../note.md", "sp": "10 Projects", "tp": "20 Areas"}
```

Top 200 edges that cross PARA category boundaries.

### `gr.cl` — Tag clusters

```json
{"writing": ["10 Projects/小说创作/note1.md", "10 Projects/小说创作/note2.md"]}
```

Top 30 tags mapped to all notes bearing that tag.

## Excluded paths

The indexer skips these top-level directories:
- `.obsidian/`, `.git/`, `.codex/`, `.claude/`, `.agents/`, `.learnings/`, `.skill-staging/`

And these sub-directories anywhere in the tree:
- `_assets/`, `node_modules/`

## Limitations

The index does NOT capture:
- Note body content beyond H2 headers
- Inline tags within body text (only frontmatter `tags`)
- Heading hierarchy beyond H2 (no H3, H4, etc.)
- Embedded images, dataview queries, code blocks
- Block references (`[[...^blockid]]`)
- Embed wikilinks (`![[...]]`)
- Unresolved wikilinks (only counted in `meta.ul`)
