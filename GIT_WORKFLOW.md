# Git workflow guide for Heat Manager

This guide is written for GitHub Desktop on Windows 11.
Read this before making your first commit.

---

## Commit message format

Every commit message follows this structure:

```
<type>(<scope>): <what you did>
```

The first line is max 72 characters. Add a blank line and more detail below if needed.

### Types

| Type | When to use |
|------|-------------|
| `feat` | New feature, new entity, new service, new engine |
| `fix` | Bug fix |
| `docs` | Only README, CHANGELOG, GIT_WORKFLOW, STATUS, or code comments — no logic changed |
| `test` | Adding or updating tests only |
| `refactor` | Cleaned up code, no behaviour change |
| `chore` | Version bump, manifest update, hacs.json, CI config |
| `trans` | Translation strings only (en.json / da.json / strings.json) |
| `style` | Formatting only — ran `ruff format`, nothing else |

### Scopes

Use the name of the file or feature you changed:

`controller` · `presence` · `window` · `preheat` · `season` · `waste` ·
`coordinator` · `config_flow` · `entities` · `frontend` · `panel` · `card` ·
`websocket` · `diagnostics` · `tests` · `docs` · `ci`

### Real examples

```
feat(controller): add ON/PAUSE/OFF state machine with guard decorator
feat(season): add SeasonEngine — AUTO resolves to WINTER/SUMMER from outdoor temp
feat(waste): add WasteCalculator — proper kWh estimation with midnight reset
feat(preheat): add PreheatEngine — fires on travel_time_home below lead time
feat(diagnostics): add async_get_config_entry_diagnostics for Gold IQS
feat(frontend): serve logo as static HTTP path, remove idle Energi i dag section
fix(window): B3 - restore schedule only when presence is active on close
fix(window): B1 - remove leading dot from lukas_vindue_contact entity ID
fix(frontend): eliminate FOUC — style-once pattern + replaceWith() in panel
fix(panel): deduplicate Lovelace resources, fix CARDS_FILE typo
fix(card): rewrite as vanilla JS — card now appears in Lovelace picker
docs(readme): add pre-heat setup section and updated entity table
chore(manifest): bump version 0.1.0 → 0.2.0
test(season): add regression test for same-day double-count guard
trans(da): add exceptions section with Danish error messages
```

### Rules

- Use the imperative (command) form: "add", "fix", "remove" — not "added" or "fixes"
- No period at the end of the subject line
- Bug fixes reference the bug ID: `fix(window): B1 - ...`
- One logical change per commit — do not bundle unrelated changes
- If the commit closes a GitHub issue, add `Closes #12` on a line in the body
- Never bump the version without updating CHANGELOG.md in the same commit

---

## Branching

| Branch | Purpose |
|--------|---------
| `main` | Always release-ready. Only merge here when releasing a version. |
| `dev` | All work-in-progress merges here first. |
| `feature/<n>` | New features, branched from `dev` |
| `fix/<n>` | Bug fixes, branched from `dev` |
| `docs/<n>` | Documentation only, branched from `dev` |

### Creating a branch in GitHub Desktop

1. Click **Current Branch** at the top.
2. Click **New Branch**.
3. Name it: `feature/preheat-engine` or `fix/b1-lukas-window`.
4. Base it on `dev` (not `main`).

---

## Before every commit — checklist

Run through this list before clicking **Commit** in GitHub Desktop:

- [ ] Code is formatted: `ruff format custom_components/heat_manager`
- [ ] No linting errors: `ruff check custom_components/heat_manager`
- [ ] Tests pass: `pytest tests/`
- [ ] If new translation string added: both `en.json` and `da.json` updated in same commit
- [ ] If new entity added: `icons.json` updated with icon entry
- [ ] If exception raised: `strings.json` / `en.json` / `da.json` have `exceptions` entry
- [ ] If version bumped: `CHANGELOG.md` updated in same commit
- [ ] `quality_scale.yaml` updated if an IQS rule was completed
- [ ] Commit message follows the format above
- [ ] Only one logical change in this commit

---

## Releasing a new version

1. Move all entries from `[Unreleased]` in `CHANGELOG.md` to a new `[X.Y.Z] - YYYY-MM-DD` section.
2. Update `"version"` in `manifest.json`.
3. Update `VERSION` in `const.py`.
4. Commit on `dev`: `chore(manifest): bump version X.X.X → X.Y.Z`
5. Merge `dev` → `main` via a Pull Request on GitHub.
6. On GitHub: create a new Release, tag it `vX.Y.Z`, paste the CHANGELOG section as release notes.

### Version number rules

```
MAJOR.MINOR.PATCH

MAJOR  Breaking change — config entry schema changed, entities renamed/removed
MINOR  New feature, new entity, new service, new engine — backwards compatible
PATCH  Bug fix, translation update, documentation only
```

---

## Version history quick reference

| Version | Date | Type | Highlights |
|---------|------|------|-----------|
| 0.1.0 | 2026-03-20 | Initial | Foundation: controller, presence, window engines, config flow, translations, 36 tests |
| 0.2.0 | 2026-03-21 | Minor | Season, waste, preheat engines; Gold IQS; diagnostics; HACS; FOUC fixes; 58 tests |
| 0.2.9 | 2026-03-28 | Patch | PID controller, anti-windup, per-room temp sensor, Netatmo HAP local writes, energy tracking |
| 0.3.0 | 2026-03-29 | Minor | Frontend redesign (Indeklima design system), panel sidebar, Lovelace card resource registration, SVG rings |
| 0.3.1 | 2026-03-28 | Patch | Fixed B-CARD-IAH (insertAdjacentHTML in card picker), entity ID resolution after reinstall |
| 0.3.2 | 2026-03-29 | Patch | Fixed B-429 (Netatmo API rate limit on concurrent calls via asyncio.Lock), meteorological seasons (Spring/Autumn) |
| 0.3.3 | 2026-04-21 | Patch | Logo served as static HTTP path (shadow DOM fix), removed "Energi i dag" overview section (always-zero clutter) |
| 0.74.6 | 2026-12-22 | Patch | Boost duration chooser (panel and mobile card), two-press On/Off/Fravær, away_active flag, WebSocket config bounds, panel quick-stat and refresh fixes |
| 0.74.7 | 2026-12-22 | Patch | Frontend: translated Boost and OK labels, card editor boost temperature range aligned to 15–32 °C |
| 0.74.8 | 2026-12-22 | Patch | Room deletion/rename cleans up doors and room state, calibration pruning, Æ/Ø/Å room lookup in mobile card, away colour in topbar, translated Boost/OK labels |
| 0.74.9 | 2026-12-23 | Patch | Shutdown snapshot failures logged at WARNING instead of DEBUG |
| 0.74.10 | 2026-12-23 | Patch | Window-open valve writes counted in trv_writes diagnostic (send unchanged) |
| 0.74.11 | 2026-12-23 | Patch | Panel split step A (CSS in heat-manager-panel.css) and B (config tab in heat-manager-panel-config.js) |
| 0.74.12 | 2026-12-23 | Patch | CI fix: translation test reads every heat-manager frontend file after the panel split |
| 0.74.13 | 2026-12-23 | Patch | Panel split phase C: rooms tab moved to heat-manager-panel-rooms.js |
| 0.74.14 | 2026-12-23 | Patch | Fix: missing commas in heat-manager-panel-rooms.js broke the panel load |
| 0.74.15 | 2026-12-23 | Patch | Panel split phase D: controller methods moved to heat-manager-panel-controller.js |
| 0.74.16 | 2026-12-23 | Patch | Panel split phase E: smart line moved to heat-manager-panel-smart.js |
| 0.74.17 | 2026-12-25 | Patch | Panel split phase F: event wiring moved to heat-manager-panel-events.js |
| 0.74.18 | 2026-12-25 | Patch | Smart line: attention badge and edge, info section in detail |
| 0.74.19 | 2026-12-25 | Patch | History: repeated events merge into one line with a count |
| 0.74.20 | 2026-12-25 | Patch | Smart line: neutral when ok, colour only for things to check |
| 0.74.21 | 2026-12-25 | Patch | Icons: emoji-to-MDI map module; smart line uses MDI (step 1 of 3) |
| 0.74.22 | 2026-12-25 | Patch | Icons: MDI step 2 (panel, rooms, controller, smart line, config, card) |
| 0.74.23 | 2026-12-25 | Patch | Icons: MDI step 3, all remaining symbols in panel, card and smart line |
| 0.74.24 | 2026-12-25 | Patch | Icons: missing MDI mappings (battery, snail, party); UI warnings as MDI; push text without emoji |
| 0.74.25 | 2026-12-25 | Patch | Refactor: config flow schemas moved to config_schemas.py (phase 1 of config_flow split) |
| 0.74.26 | 2026-12-25 | Patch | Fix: Netatmo backend test patch target moved to config_schemas |
| 0.74.27 | 2026-12-25 | Patch | Refactor: options flow moved to options_flow.py (phase 2 of config_flow split) |
| 0.74.28 | 2026-12-25 | Minor | Status engine: appear/clear hysteresis, TTL and restart grace (not yet wired) |
| 0.74.29 | 2026-12-25 | Minor | Status engine connected to the active-issue list in the payload |
| 0.74.30 | 2026-12-25 | Patch | Fix: mypy error in status engine severity lookup |
| 0.74.31 | 2026-12-25 | Patch | Feat: speaker selection for House Voice briefings (not yet wired) |
| 0.74.32 | 2026-12-25 | Patch | Feat: House Voice speaker options for rooms and fallback |
| 0.74.33 | 2026-12-25 | Patch | Feat: House Voice briefing packet, due check and result handling (not yet wired) |
| 0.74.34 | 2026-12-25 | Patch | Feat: House Voice wired into presence and window notifications (dry run silent, mobile fallback) |
| 0.74.35 | 2026-12-25 | Patch | Fix: mypy errors in House Voice briefing, client and window notification |
| 0.74.36 | 2026-12-25 | Patch | Refactor: status-line issue list moved to payload_issues.py (pure move) |
| 0.74.37 | 2026-12-25 | Patch | Feat: House Voice test button (dry-run briefing and persistent notification with the answer) |
| 0.74.38 | 2026-12-25 | Patch | Feat: House Voice spoken test button; hello answer stored; House Voice results logged at INFO |
| 0.74.39 | 2026-12-25 | Patch | Fix: House Voice hello at startup and on sensor change, same pattern as Indeklima and plant_seer |
