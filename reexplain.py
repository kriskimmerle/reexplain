#!/usr/bin/env python3
"""reexplain - Regex Explainer & Tester CLI.

Explain regular expressions in plain English, test them against strings,
and visualize capture groups. Zero dependencies — stdlib only.

Usage:
    reexplain explain "^https?://[\\w.-]+\\.[a-z]{2,}"
    reexplain test "\\d{3}-\\d{4}" "555-1234" "abc" "867-5309"
    reexplain groups "(\\d{3})-(\\d{4})" "555-1234"
    reexplain analyze "(?P<year>\\d{4})-(?P<month>\\d{2})-(?P<day>\\d{2})"
"""

from __future__ import annotations

__version__ = "1.0.0"

import argparse
import json
import os
import re
import sre_parse
import sys
from typing import Optional


# ---------------------------------------------------------------------------
# AST → English translation
# ---------------------------------------------------------------------------

CATEGORY_NAMES = {
    sre_parse.CATEGORY_DIGIT: "digit (0-9)",
    sre_parse.CATEGORY_NOT_DIGIT: "non-digit",
    sre_parse.CATEGORY_SPACE: "whitespace",
    sre_parse.CATEGORY_NOT_SPACE: "non-whitespace",
    sre_parse.CATEGORY_WORD: "word character (a-z, A-Z, 0-9, _)",
    sre_parse.CATEGORY_NOT_WORD: "non-word character",
}

AT_NAMES = {
    sre_parse.AT_BEGINNING: "start of string",
    sre_parse.AT_BEGINNING_STRING: "start of string",
    sre_parse.AT_BEGINNING_LINE: "start of line",
    sre_parse.AT_END: "end of string",
    sre_parse.AT_END_STRING: "end of string",
    sre_parse.AT_END_LINE: "end of line",
    sre_parse.AT_BOUNDARY: "word boundary",
    sre_parse.AT_NON_BOUNDARY: "non-word-boundary",
    sre_parse.AT_UNI_BOUNDARY: "word boundary (Unicode)",
    sre_parse.AT_UNI_NON_BOUNDARY: "non-word-boundary (Unicode)",
    sre_parse.AT_LOC_BOUNDARY: "word boundary (locale)",
    sre_parse.AT_LOC_NON_BOUNDARY: "non-word-boundary (locale)",
}

# Printable name for a character
def char_name(code: int) -> str:
    ch = chr(code)
    if ch == "\n": return "newline"
    if ch == "\r": return "carriage return"
    if ch == "\t": return "tab"
    if ch == " ": return "space"
    return repr(ch) if not ch.isprintable() else f"'{ch}'"


def range_name(lo: int, hi: int) -> str:
    return f"{char_name(lo)} to {char_name(hi)}"


def describe_charset(items) -> str:
    """Describe a character set (IN node)."""
    parts = []
    negate = False
    for op, av in items:
        if op == sre_parse.NEGATE:
            negate = True
        elif op == sre_parse.LITERAL:
            parts.append(char_name(av))
        elif op == sre_parse.RANGE:
            lo, hi = av
            parts.append(range_name(lo, hi))
        elif op == sre_parse.CATEGORY:
            parts.append(CATEGORY_NAMES.get(av, f"category({av})"))
    desc = ", ".join(parts)
    if negate:
        return f"any character NOT in [{desc}]"
    return f"any of [{desc}]"


def describe_quantifier(lo: int, hi, inner_desc: str) -> str:
    """Describe a repetition quantifier."""
    MAXREPEAT = sre_parse.MAXREPEAT
    if lo == 0 and hi == 1:
        return f"optionally {inner_desc}"
    elif lo == 0 and hi == MAXREPEAT:
        return f"zero or more of {inner_desc}"
    elif lo == 1 and hi == MAXREPEAT:
        return f"one or more of {inner_desc}"
    elif lo == hi:
        return f"exactly {lo} of {inner_desc}"
    elif hi == MAXREPEAT:
        return f"{lo} or more of {inner_desc}"
    else:
        return f"{lo} to {hi} of {inner_desc}"


def explain_node(op, av, depth: int = 0) -> list[str]:
    """Convert a single sre_parse node to English description(s)."""
    lines = []
    indent = "  " * depth
    MAXREPEAT = sre_parse.MAXREPEAT

    if op == sre_parse.LITERAL:
        lines.append(f"{indent}Match {char_name(av)}")

    elif op == sre_parse.NOT_LITERAL:
        lines.append(f"{indent}Match any character except {char_name(av)}")

    elif op == sre_parse.ANY:
        lines.append(f"{indent}Match any character (except newline)")

    elif op == sre_parse.IN:
        lines.append(f"{indent}Match {describe_charset(av)}")

    elif op == sre_parse.AT:
        name = AT_NAMES.get(av, f"anchor({av})")
        lines.append(f"{indent}Assert {name}")

    elif op == sre_parse.CATEGORY:
        name = CATEGORY_NAMES.get(av, f"category({av})")
        lines.append(f"{indent}Match {name}")

    elif op in (sre_parse.MAX_REPEAT, sre_parse.MIN_REPEAT):
        lo, hi, subpattern = av
        lazy = " (lazy/non-greedy)" if op == sre_parse.MIN_REPEAT else ""
        inner = explain_pattern(subpattern, depth + 1)
        if len(inner) == 1:
            # Inline simple patterns
            inner_desc = inner[0].strip()
            q = describe_quantifier(lo, hi, inner_desc)
            lines.append(f"{indent}{q}{lazy}")
        else:
            q = describe_quantifier(lo, hi, "the following")
            lines.append(f"{indent}{q}{lazy}:")
            lines.extend(inner)

    elif op == sre_parse.SUBPATTERN:
        group_id, add_flags, del_flags, subpattern = av
        inner = explain_pattern(subpattern, depth + 1)
        if group_id:
            # Check for named groups
            lines.append(f"{indent}Capture group #{group_id}:")
            lines.extend(inner)
        else:
            lines.append(f"{indent}Non-capturing group:")
            lines.extend(inner)

    elif op == sre_parse.GROUPREF:
        lines.append(f"{indent}Back-reference to group #{av}")

    elif op == sre_parse.ASSERT:
        direction, subpattern = av
        inner = explain_pattern(subpattern, depth + 1)
        if direction == 1:
            lines.append(f"{indent}Lookahead (must be followed by):")
        else:
            lines.append(f"{indent}Lookbehind (must be preceded by):")
        lines.extend(inner)

    elif op == sre_parse.ASSERT_NOT:
        direction, subpattern = av
        inner = explain_pattern(subpattern, depth + 1)
        if direction == 1:
            lines.append(f"{indent}Negative lookahead (must NOT be followed by):")
        else:
            lines.append(f"{indent}Negative lookbehind (must NOT be preceded by):")
        lines.extend(inner)

    elif op == sre_parse.BRANCH:
        branches = av[1] if isinstance(av, tuple) else av
        lines.append(f"{indent}Match one of these alternatives:")
        for i, branch in enumerate(branches):
            lines.append(f"{indent}  Option {i+1}:")
            lines.extend(explain_pattern(branch, depth + 2))

    elif op == sre_parse.GROUPREF_EXISTS:
        group_id, yes_pattern, no_pattern = av
        lines.append(f"{indent}If group #{group_id} matched:")
        lines.extend(explain_pattern(yes_pattern, depth + 1))
        if no_pattern:
            lines.append(f"{indent}Otherwise:")
            lines.extend(explain_pattern(no_pattern, depth + 1))

    else:
        lines.append(f"{indent}[{sre_parse.OPCODES.get(op, op)}]")

    return lines


def explain_pattern(parsed, depth: int = 0) -> list[str]:
    """Convert a parsed pattern to English descriptions."""
    lines = []
    # Collapse consecutive LITERAL nodes into a string
    i = 0
    items = list(parsed)
    while i < len(items):
        op, av = items[i]
        if op == sre_parse.LITERAL:
            # Collect consecutive literals
            chars = [chr(av)]
            j = i + 1
            while j < len(items) and items[j][0] == sre_parse.LITERAL:
                chars.append(chr(items[j][1]))
                j += 1
            if len(chars) > 1:
                indent = "  " * depth
                s = "".join(chars)
                lines.append(f'{indent}Match "{s}"')
                i = j
                continue
        lines.extend(explain_node(op, av, depth))
        i += 1
    return lines


def explain_regex(pattern: str, flags: int = 0) -> list[str]:
    """Parse a regex and return English explanation lines."""
    try:
        parsed = sre_parse.parse(pattern, flags)
    except re.error as e:
        return [f"Error: Invalid regex — {e}"]

    lines = []
    lines.append(f"Pattern: {pattern}")
    lines.append("")

    # Check for named groups
    named = {}
    try:
        compiled = re.compile(pattern, flags)
        named = {v: k for k, v in compiled.groupindex.items()}
    except re.error:
        pass

    explanation = explain_pattern(parsed)

    # Post-process: annotate named groups
    for i, line in enumerate(explanation):
        for gid, gname in named.items():
            if f"group #{gid}" in line:
                explanation[i] = line.replace(f"group #{gid}", f'group #{gid} ("{gname}")')

    lines.extend(explanation)

    # Summary
    try:
        compiled = re.compile(pattern, flags)
        lines.append("")
        lines.append(f"Groups: {compiled.groups} total")
        if named:
            names = ", ".join(f'{v} (#{k})' for k, v in sorted(named.items()))
            lines.append(f"Named: {names}")
    except re.error:
        pass

    return lines


# ---------------------------------------------------------------------------
# Test mode
# ---------------------------------------------------------------------------

def test_regex(pattern: str, test_strings: list[str], flags: int = 0) -> list[dict]:
    """Test a regex against strings, return results."""
    try:
        compiled = re.compile(pattern, flags)
    except re.error as e:
        return [{"error": str(e)}]

    results = []
    for s in test_strings:
        m = compiled.search(s)
        if m:
            result = {
                "input": s,
                "match": True,
                "full_match": m.group(0) == s,
                "matched_text": m.group(0),
                "span": list(m.span()),
                "groups": list(m.groups()),
            }
            if compiled.groupindex:
                result["named_groups"] = {k: m.group(k) for k in compiled.groupindex}
        else:
            result = {
                "input": s,
                "match": False,
            }
        results.append(result)
    return results


def find_all(pattern: str, text: str, flags: int = 0) -> list[dict]:
    """Find all matches in text."""
    try:
        compiled = re.compile(pattern, flags)
    except re.error as e:
        return [{"error": str(e)}]

    matches = []
    for m in compiled.finditer(text):
        match_info = {
            "matched_text": m.group(0),
            "span": list(m.span()),
            "groups": list(m.groups()),
        }
        if compiled.groupindex:
            match_info["named_groups"] = {k: m.group(k) for k in compiled.groupindex}
        matches.append(match_info)
    return matches


# ---------------------------------------------------------------------------
# Analyze mode (comprehensive)
# ---------------------------------------------------------------------------

def analyze_regex(pattern: str, flags: int = 0) -> dict:
    """Comprehensive analysis of a regex pattern."""
    analysis = {
        "pattern": pattern,
        "valid": True,
        "explanation": [],
        "groups": 0,
        "named_groups": {},
        "flags": [],
        "complexity": "simple",
        "warnings": [],
    }

    try:
        compiled = re.compile(pattern, flags)
    except re.error as e:
        analysis["valid"] = False
        analysis["error"] = str(e)
        return analysis

    analysis["explanation"] = explain_regex(pattern, flags)
    analysis["groups"] = compiled.groups
    analysis["named_groups"] = dict(compiled.groupindex)

    # Flag names
    flag_names = {
        re.IGNORECASE: "IGNORECASE",
        re.MULTILINE: "MULTILINE",
        re.DOTALL: "DOTALL",
        re.VERBOSE: "VERBOSE",
        re.ASCII: "ASCII",
        re.UNICODE: "UNICODE",
    }
    for flag, name in flag_names.items():
        if flags & flag:
            analysis["flags"].append(name)

    # Complexity heuristics
    has_lookahead = "(?=" in pattern or "(?!" in pattern
    has_lookbehind = "(?<=" in pattern or "(?<!" in pattern
    has_backref = bool(re.search(r"\\[1-9]", pattern))
    has_alternation = "|" in pattern
    nested_groups = pattern.count("(") > 3

    complexity_score = sum([
        has_lookahead, has_lookbehind, has_backref,
        has_alternation, nested_groups, len(pattern) > 80,
    ])
    if complexity_score >= 3:
        analysis["complexity"] = "complex"
    elif complexity_score >= 1:
        analysis["complexity"] = "moderate"

    # Warnings
    if ".*" in pattern and not (pattern.startswith("^") or pattern.endswith("$")):
        analysis["warnings"].append("'.*' without anchors may match more than intended")
    if pattern.count("(") != pattern.count(")"):
        analysis["warnings"].append("Unbalanced parentheses")
    if re.search(r"\(\?P<\w+>.*\(\?P<\w+>", pattern) and has_backref:
        analysis["warnings"].append("Named groups with backreferences can be hard to maintain")
    if ".+" in pattern or ".*" in pattern:
        if not (has_lookahead or has_lookbehind):
            pass  # Common, not always a problem
    catastrophic = re.search(r"\([^)]*[+*][^)]*\)[+*]", pattern)
    if catastrophic:
        analysis["warnings"].append(
            "Potential catastrophic backtracking: nested quantifiers detected. "
            "Consider using atomic groups or possessive quantifiers."
        )

    return analysis


# ---------------------------------------------------------------------------
# Output formatting
# ---------------------------------------------------------------------------

BOLD = "\033[1m"
DIM = "\033[2m"
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"


def supports_color() -> bool:
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def format_explanation(lines: list[str]) -> str:
    color = supports_color()
    output = []
    for line in lines:
        if color:
            if line.startswith("Pattern:"):
                output.append(f"{BOLD}{line}{RESET}")
            elif line.startswith("Groups:") or line.startswith("Named:"):
                output.append(f"{DIM}{line}{RESET}")
            else:
                output.append(line)
        else:
            output.append(line)
    return "\n".join(output)


def format_test_results(pattern: str, results: list[dict]) -> str:
    color = supports_color()
    lines = []
    if color:
        lines.append(f"{BOLD}Pattern:{RESET} {pattern}")
    else:
        lines.append(f"Pattern: {pattern}")
    lines.append("")

    for r in results:
        if "error" in r:
            lines.append(f"Error: {r['error']}")
            continue

        inp = r["input"]
        if r["match"]:
            sym = f"{GREEN}✓{RESET}" if color else "✓"
            matched = r["matched_text"]
            span = r["span"]
            lines.append(f"  {sym} \"{inp}\"")
            if r.get("full_match"):
                lines.append(f"    Full match: \"{matched}\"")
            else:
                lines.append(f"    Partial match: \"{matched}\" at [{span[0]}:{span[1]}]")
            if r.get("groups") and any(g is not None for g in r["groups"]):
                for i, g in enumerate(r["groups"], 1):
                    if g is not None:
                        lines.append(f"    Group {i}: \"{g}\"")
            if r.get("named_groups"):
                for name, val in r["named_groups"].items():
                    if val is not None:
                        lines.append(f"    {name}: \"{val}\"")
        else:
            sym = f"{RED}✗{RESET}" if color else "✗"
            lines.append(f"  {sym} \"{inp}\" — no match")
        lines.append("")

    matched = sum(1 for r in results if r.get("match"))
    total = len(results)
    lines.append(f"Results: {matched}/{total} matched")
    return "\n".join(lines)


def format_analysis(analysis: dict) -> str:
    color = supports_color()
    lines = []

    if color:
        lines.append(f"{BOLD}reexplain v{__version__} — Regex Analysis{RESET}")
    else:
        lines.append(f"reexplain v{__version__} — Regex Analysis")
    lines.append("=" * 50)

    if not analysis["valid"]:
        lines.append(f"Pattern: {analysis['pattern']}")
        lines.append(f"Status: INVALID — {analysis.get('error', 'unknown error')}")
        return "\n".join(lines)

    lines.append(f"Pattern: {analysis['pattern']}")
    lines.append(f"Complexity: {analysis['complexity']}")
    lines.append(f"Groups: {analysis['groups']}")
    if analysis["named_groups"]:
        names = ", ".join(f"{k} (#{v})" for k, v in analysis["named_groups"].items())
        lines.append(f"Named: {names}")
    if analysis["flags"]:
        lines.append(f"Flags: {', '.join(analysis['flags'])}")

    if analysis["warnings"]:
        lines.append("")
        if color:
            lines.append(f"{YELLOW}⚠ Warnings:{RESET}")
        else:
            lines.append("⚠ Warnings:")
        for w in analysis["warnings"]:
            lines.append(f"  - {w}")

    lines.append("")
    lines.append("Explanation:")
    lines.append("-" * 50)
    for line in analysis["explanation"]:
        if line.startswith("Pattern:") or line.startswith("Groups:") or line.startswith("Named:"):
            continue
        if line.strip():
            lines.append(f"  {line}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_flags(flag_str: str) -> int:
    """Parse flag string like 'ims' into re flags."""
    flags = 0
    flag_map = {
        "i": re.IGNORECASE,
        "m": re.MULTILINE,
        "s": re.DOTALL,
        "x": re.VERBOSE,
        "a": re.ASCII,
        "u": re.UNICODE,
    }
    for ch in flag_str:
        if ch in flag_map:
            flags |= flag_map[ch]
    return flags


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reexplain",
        description="Regex explainer & tester. Zero dependencies.",
    )
    sub = parser.add_subparsers(dest="command")

    # explain
    p_explain = sub.add_parser("explain", help="Explain a regex in plain English")
    p_explain.add_argument("pattern", help="Regex pattern")
    p_explain.add_argument("--flags", default="", help="Flags: i=ignorecase, m=multiline, s=dotall, x=verbose")

    # test
    p_test = sub.add_parser("test", help="Test a regex against strings")
    p_test.add_argument("pattern", help="Regex pattern")
    p_test.add_argument("strings", nargs="+", help="Strings to test")
    p_test.add_argument("--flags", default="", help="Regex flags")

    # groups
    p_groups = sub.add_parser("groups", help="Show capture groups for matches")
    p_groups.add_argument("pattern", help="Regex pattern")
    p_groups.add_argument("string", help="String to match")
    p_groups.add_argument("--flags", default="", help="Regex flags")
    p_groups.add_argument("--all", action="store_true", help="Find all matches")

    # analyze
    p_analyze = sub.add_parser("analyze", help="Comprehensive regex analysis")
    p_analyze.add_argument("pattern", help="Regex pattern")
    p_analyze.add_argument("--flags", default="", help="Regex flags")
    p_analyze.add_argument("--format", choices=["text", "json"], default="text")

    # Common
    parser.add_argument("--version", action="version", version=f"reexplain {__version__}")

    # Handle no-subcommand case: if first arg looks like a pattern, default to explain
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    flags = parse_flags(getattr(args, "flags", ""))

    if args.command == "explain":
        lines = explain_regex(args.pattern, flags)
        print(format_explanation(lines))

    elif args.command == "test":
        results = test_regex(args.pattern, args.strings, flags)
        print(format_test_results(args.pattern, results))

    elif args.command == "groups":
        if args.all:
            matches = find_all(args.pattern, args.string, flags)
            if not matches:
                print(f"No matches found in \"{args.string}\"")
                return 1
            for i, m in enumerate(matches):
                print(f"Match {i+1}: \"{m['matched_text']}\" at [{m['span'][0]}:{m['span'][1]}]")
                for j, g in enumerate(m.get("groups", []), 1):
                    if g is not None:
                        print(f"  Group {j}: \"{g}\"")
                if m.get("named_groups"):
                    for name, val in m["named_groups"].items():
                        if val is not None:
                            print(f"  {name}: \"{val}\"")
                print()
            print(f"Total: {len(matches)} match(es)")
        else:
            results = test_regex(args.pattern, [args.string], flags)
            print(format_test_results(args.pattern, results))

    elif args.command == "analyze":
        analysis = analyze_regex(args.pattern, flags)
        if args.format == "json":
            # Remove non-serializable items
            output = {k: v for k, v in analysis.items() if k != "explanation"}
            output["explanation"] = [l for l in analysis["explanation"] if l.strip()]
            print(json.dumps(output, indent=2))
        else:
            print(format_analysis(analysis))

    return 0


if __name__ == "__main__":
    sys.exit(main())
