# reexplain

**Regex explainer & tester CLI. Zero dependencies.**

Explain regular expressions in plain English, test them against strings, visualize capture groups, and detect common pitfalls — all from the command line.

```bash
$ reexplain explain '^https?://(?:www\.)?([a-zA-Z0-9-]+(?:\.[a-zA-Z]{2,})+)(/\S*)?$'

Pattern: ^https?://(?:www\.)?([a-zA-Z0-9-]+(?:\.[a-zA-Z]{2,})+)(/\S*)?$

Assert start of string
Match "http"
optionally Match 's'
Match "://"
optionally Match "www."
Capture group #1:
  one or more of Match any of ['a' to 'z', 'A' to 'Z', '0' to '9', '-']
  one or more of the following:
    Match '.'
    2 or more of Match any of ['a' to 'z', 'A' to 'Z']
optionally the following:
  Capture group #2:
    Match '/'
    zero or more of Match any of [non-whitespace]
Assert end of string

Groups: 2 total
```

## Why?

[regex101.com](https://regex101.com) is great — but it's a website. When you're in a terminal debugging a regex, you want answers right there. No browser, no copy-paste, no internet required.

## Installation

```bash
curl -O https://raw.githubusercontent.com/kriskimmerle/reexplain/main/reexplain.py
chmod +x reexplain.py
```

## Commands

### `explain` — Translate regex to English

```bash
reexplain explain '\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
```

### `test` — Test against strings

```bash
$ reexplain test '\d{3}-\d{4}' "555-1234" "abc" "867-5309"

  ✓ "555-1234" — Full match
  ✗ "abc" — no match
  ✓ "867-5309" — Full match

Results: 2/3 matched
```

### `groups` — Show capture groups

```bash
$ reexplain groups '(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})' "2026-02-01" --all

Match 1: "2026-02-01" at [0:10]
  year: "2026"
  month: "02"
  day: "01"
```

### `analyze` — Comprehensive analysis

```bash
$ reexplain analyze '(a+)+b'

Pattern: (a+)+b
Complexity: simple
Groups: 1

⚠ Warnings:
  - Potential catastrophic backtracking: nested quantifiers detected.

Explanation:
  one or more of the following:
    Capture group #1:
      one or more of Match 'a'
  Match 'b'
```

## Features

- **Plain English explanations** of any Python-compatible regex
- **Match testing** against multiple strings
- **Capture group visualization** with named group support
- **Comprehensive analysis** with complexity rating and warnings
- **Catastrophic backtracking detection** (nested quantifiers)
- **JSON output** for scripting (`analyze --format json`)
- **Flag support**: `-i` ignorecase, `-m` multiline, `-s` dotall, `-x` verbose
- Handles: alternation, lookahead/lookbehind, backreferences, character classes, Unicode categories, all quantifiers

## Pattern Elements Explained

| Regex | reexplain says |
|-------|----------------|
| `\d` | digit (0-9) |
| `\w` | word character (a-z, A-Z, 0-9, _) |
| `\s` | whitespace |
| `[a-zA-Z]` | any of ['a' to 'z', 'A' to 'Z'] |
| `(?:...)` | Non-capturing group |
| `(?P<name>...)` | Capture group #N ("name") |
| `(?=...)` | Lookahead (must be followed by) |
| `(?!...)` | Negative lookahead (must NOT be followed by) |
| `{2,5}` | 2 to 5 of ... |
| `*?` | zero or more (lazy/non-greedy) |

## Requirements

- Python 3.10+
- No dependencies (uses stdlib `sre_parse`)

## License

MIT
