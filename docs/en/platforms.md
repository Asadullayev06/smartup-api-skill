# AI Platform Installation & Compatibility Guide

> [!NOTE]
> **Conservative Compatibility Reporting:** Only installation packaging (`skills/smartup-api/`), frontmatter/progressive-disclosure budgets, standalone stdlib script portability, and offline deterministic rule routing were directly executable in this Linux CI/VM environment (external AI agent CLIs and live LLM keys are not installed here). Target paths below are verified against each platform's published documentation.

## Supported Agent Skills Platforms

| Platform | Documented Skill Directory | Discovery & Context Budget Notes | Test Status in Current Env |
| --- | --- | --- | --- |
| **Agent Skills Specification** | `skills/smartup-api/` (or unpacked release ZIP) | Standard YAML frontmatter (`name`, `description`, `compatibility`, `metadata`) + `SKILL.md` `< 150` lines | **Installation, ZIP, stdlib scripts & discovery tested** |
| **Google Antigravity** | `<workspace>/.agents/skills/smartup-api/` | Antigravity discovers skills in `.agents/skills/` (does **not** load `.gemini/skills/`) | **Documented target + standalone skill verified** (no `antigravity` CLI in VM) |
| **OpenAI Codex** | `<repo>/.agents/skills/smartup-api/` or `$HOME/.agents/skills/smartup-api/` | Respects compact `2%` / `8,000`-character skill listing budget | **Documented target** (`codex` CLI unavailable in VM) |
| **Claude Code** | `<project>/.claude/skills/smartup-api/` or `~/.claude/skills/smartup-api/` | Compact `SKILL.md` fits well below `1%` / `1,536`-char trigger & `5k`-token compaction budget | **Documented target** (`claude` CLI unavailable in VM) |
| **Cursor** | `<project>/.cursor/skills/smartup-api/` or `.agents/skills/smartup-api/` | Loads project/user `SKILL.md` + `references/` on demand | **Documented target** (`cursor` CLI unavailable in VM) |
| **Gemini CLI** | `<project>/.gemini/skills/smartup-api/` or `.agents/skills/` alias | Verify loaded skills interactively via `/skills list` | **Documented target** (`gemini` CLI unavailable in VM) |
| **Hermes Agent** | `~/.hermes/skills/smartup-api/` | Standard `SKILL.md` + bundled `scripts/` / `assets/` | **Documented target** (`hermes` CLI unavailable in VM) |

## Quick Copy Installation

Copy `skills/smartup-api/` directly into the target directory for your tool:

```bash
# Example for Antigravity / Codex workspace discovery
mkdir -p .agents/skills
cp -r skills/smartup-api .agents/skills/smartup-api

# Example for Claude Code project discovery
mkdir -p .claude/skills
cp -r skills/smartup-api .claude/skills/smartup-api
```

Verify standalone functionality with Python 3.12+ standard library only (zero third-party packages required):

```bash
python skills/smartup-api/scripts/validate_catalog.py skills/smartup-api/assets/catalog.json
python skills/smartup-api/scripts/search_api.py --query "заказ" --risk read
```
