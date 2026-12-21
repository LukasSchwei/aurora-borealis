<p align="center">
  <img src="docs/banners/hero-banner.svg" alt="Aurora Borealis" width="900" />
</p>

<p align="center">
  <a href="https://github.com/LukasSchwei/aurora-borealis/releases/latest">
    <img src="https://img.shields.io/github/v/release/LukasSchwei/aurora-borealis?style=flat-square&color=34d399&label=Release" alt="Latest Release" />
  </a>
  <a href="https://github.com/LukasSchwei/aurora-borealis/actions/workflows/ci.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/LukasSchwei/aurora-borealis/ci.yml?branch=main&style=flat-square&label=CI" alt="CI Status" />
  </a>
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20Windows-60a5fa?style=flat-square" alt="Linux and Windows" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/UI-PySide6%20(Qt%206)-41cd52?style=flat-square" alt="PySide6 Qt 6" />
</p>

<p align="center">
  A native, offline-first desktop character, companion, and homebrew builder for <strong>D&amp;D 5e (2014)</strong> and <strong>D&amp;D 5.5e (2024)</strong>.<br/>
  Built with Python 3 and PySide6 (Qt 6), featuring full legacy Aurora <code>.dnd5e</code> compatibility and official AcroForm PDF exports.
</p>

<p align="center">
  <a href="#features--capabilities">Features</a> &bull;
  <a href="#download--installation">Download &amp; Install</a> &bull;
  <a href="#file-formats-shortcuts--development">Formats &amp; Shortcuts</a> &bull;
  <a href="#running-tests">Tests</a>
</p>

---

<a id="features--capabilities"></a>
<p align="center">
  <img src="docs/banners/section-features.svg" alt="Features and Capabilities" width="900" />
</p>

### Character Builder & D&D 5e / 5.5e Rules
- **Character & Companion Library**: Automatically scans your OS Documents folder (`Aurora Borealis/Characters`) for `.dnd5e`, `.dnd55e`, and `.dndcomp` sheets with portrait cards, favorites, **campaign/group tags**, ruleset/class/campaign/companion filters, and live search.
- **Full D&D 5.5e (2024 PHB) Engine**: Supports Weapon Masteries, Heavy weapon STR/DEX 13+ checks, Divine & Primal Orders, Level 3 standardized subclasses, Level 19+ Epic Boons, 2024 Origin Feats, Exhaustion (0–6), Heroic Inspiration (single or multi-point), and 2024 prepared spell counts.
- **Legacy Aurora Compatibility**: Opens classic Aurora Builder `.dnd5e` files seamlessly (including `registered`-only elements, cross-pack ID resolution, multiclass `rndhp`, portraits, equipment adorners, roleplay notes, and `<append>` extensions).
- **10-Tab Builder & Full Overview**: Dedicated Overview sheet (portrait, vitals, abilities/saves, weapons, spellcasting, categorized proficiencies, features, inventory, and details), 2-step ASI selector (`+2`, `+1 / +1`, or `Feat`), custom Deity entry, **structured Session Log** (dated Session/NPC/Quest/Location/Loot entries with search & filtering), **Undo/Redo** (`Ctrl+Z` / `Ctrl+Y`), and optional **Auto-Save** with atomic writes.
- **Multiclassing, Rolled HP & Guided Level-Up**: Combine classes up to level 20 with PHB prerequisites (and manual override), per-level Average/Rolled HP tracking, combined multiclass spell slots, Pact Magic, 1/3-casters, and a **5-Step Level-Up Wizard** with before/after diff review.
- **Smart Equipment, Currency Converter & Encumbrance**: Filter by proficiency/castability, rarity, attunement rules (including high-level Artificer slots), magic/infused gear customization (`+1`/`+2`/`+3`), auto-generated **Spell Scrolls**, starting gold & unpackable adventuring packs, **50% resale**, **Currency Converter** with **custom conversion rates in Settings**, and optional **Variant Encumbrance (5× / 10× / 15× STR)**.
- **Animal Forms (Wild Shape)**: ~52 Beast & Elemental forms with 5e/5.5e Druid & Circle of the Moon eligibility rules, transformed stat blocks, and a **Custom Animal Form** editor.

### Interactive Playing Tab (Live Play)
- **Live Vitals, Conditions & Auto Concentration**: Interactive HP bar with Temp HP overlay, Damage/Heal inputs, Short/Long Rests (configurable Hit Dice spending), Death Saves, Conditions & Exhaustion roll modifiers, and **automatic Concentration CON saves (`DC = max(10, dmg // 2)`)** on damage.
- **Live Wild Shape & Live Companions**: Transform directly inside the Playing tab with live stat/AC/HP/attack swapping and overflow damage handling, and manage attached **Companions** live (HP, Temp HP, conditions, saves, initiative, and clickable attack/damage rolls).
- **Combat Buff Toggles & Custom Effects**: Toggle built-in effects (*Rage*, *Reckless Attack*, *Sneak Attack*, *Bless*, *Guidance*, *Shield*, *Shield of Faith*, *Haste*, *Power Attack -5/+10*, *Bardic Inspiration*) or create persistent custom buffs that dynamically adjust AC, Speed, and dice rolls.
- **Animated SVG Dice Roller & Spellbook**: Polyhedral SVG dice (`d4`–`d100`) with modeless Dice Roller, roll history log, color-coded spell slots, upcast formula rolling, Ritual/Concentration badges, custom resource trackers, and synced structured Session Notes.

### Companion Editor (`.dndcomp`)
- **Templates & Master Scaling**: Start from built-in 5e/5.5e templates (*Primal Companion*, *Steel Defender*, *Homunculus Servant*, *Eldritch Cannon*, *Drake Companion*, *Wildfire Spirit*, *Otherworldly Steed*, *Find Steed*, *Chain Familiars*, *Sidekick*, *Mount*, or *Custom*) with automatic AC/HP/PB scaling.
- **Live HP Tracker & Vitals**: 6-pill vitals bar (AC, Max HP, Initiative, Speed, PB, Passive Perception) plus an interactive HP progress bar with `-5`, `-1`, `+1`, `+5`, and `Full` quick controls, campaign/group tag, and live conditions.
- **Interactive Skills, Saves & Traits/Actions Studio**: Live ability modifiers and saving throw totals, 18-skill proficiency checklist, quick trait/action presets, duplicate & reorder controls, and a multiline detail editor paired with a live theme-aware stat-block sheet.

### Visual Homebrew Studio
- **Multi-Element Pack Authoring**: Build complete Aurora XML packs containing **Classes**, Races, **Subraces**, Archetypes, Feats, Spells, Weapons, Armor, Magic Items, Backgrounds, **Languages**, **Deities**, Features, and Racial Traits from starter templates or blank entries.
- **Clone Existing Elements**: Search any loaded element across all content packs and clone it directly into your homebrew pack as a starting template.
- **Full Rules, Grants & Selects**: Visually edit `<stat>` bonuses, `<grant>` elements, and `<select>` player choices alongside type-specific setters (Class Hit Die, Deity Domains/Pantheon, Language Script/Exotic, Spell/Equipment/Race properties) and `<sheet>` action cards.
- **XML Studio & Live Preview**: Real-time XML syntax highlighting and validation, bidirectional **Sync XML to Form**, one-click clipboard copy, and a styled **Live Preview** tab.

### Content Sources, Auto-Updater & Official PDF Export
- **Content Sources Manager**: Sync official Aurora Legacy GitHub indexes (`core.index`, `supplements.index`, `unearthed-arcana.index`), convert **5e.tools** JSON datasets (including full HTML-escaped descriptions and rendered tables), or import external XML directories with duplicate detection and disk-cached loading.
- **Official AcroForm PDF Export**: Exports filled 3-page 5e sheets, 2-page 2024 vector-overlay 5.5e sheets, and AcroForm Companion sheets via `qpdf` with an automatic pure-Python `pypdf` fallback.
- **Built-in Auto-Updater**: Checks GitHub Releases on startup (or manually in Settings) with automatic AppImage / Windows MSI update installation and optional relaunch.
- **Native Desktop Polish**: 100% custom themed SVG icons, frameless resizable window with Windows snapping, Dark & Light themes, 5 UI zoom stages (`80%` – `120%`), centralized Rule Overrides, and `.aurorapack` character bundle import/export.

---

<a id="download--installation"></a>
<p align="center">
  <img src="docs/banners/section-install.svg" alt="Download and Installation" width="900" />
</p>

### Prebuilt Releases (Recommended)

Download the latest native package from [**GitHub Releases**](https://github.com/LukasSchwei/aurora-borealis/releases/latest):

| Platform | Package | How to Run / Install |
| :--- | :--- | :--- |
| **Linux (x86_64)** | `Aurora-Borealis-<version>-x86_64.AppImage` | Make executable (`chmod +x Aurora-Borealis-*.AppImage`) and double-click or launch it directly. No Python setup required. |
| **Windows (x64)** | `Aurora-Borealis-<version>-x64.msi` | Run the `.msi` installer. Registers Start Menu & Desktop shortcuts plus `.dnd5e`, `.dnd55e`, `.dndcomp`, and `.aurorapack` file associations. |

> **Checksum Verification:** Every release includes a `SHA256SUMS.txt` file so you can verify download integrity before installing.

---

### Running or Installing from Source

Requires **Python 3.10+** (`PySide6 >= 6.5`, `lxml >= 4.9`, `pypdf >= 4.0`). Optional system tools: `qpdf` (faster native PDF export on Linux; `pypdf` fallback works without it) and `7z` (for extracting an existing `Aurora Setup.msi`).

#### Linux (Source / Setup Wizard)

Launch the graphical **Linux Setup Wizard** (supports **Install / Repair**, **Uninstall**, directory picker, optional Aurora Legacy & 5e.tools pack download, desktop entry, and `.dnd5e`/`.dnd55e`/`.dndcomp` MIME associations):

```bash
./setup-wizard-linux.sh
```

Or run straight from the cloned repository without installing:

```bash
./aurora-borealis
```

Headless installer & uninstaller scripts are also available in [`installer/install-linux.sh`](installer/install-linux.sh) and [`installer/uninstall-linux.sh`](installer/uninstall-linux.sh).

#### Windows (Source / Setup Wizard)

Double-click **`setup-wizard-windows.bat`** to launch the graphical **Windows Setup Wizard** (supports **Install / Repair**, **Uninstall**, target directory picker, optional content pack download, Desktop & Start Menu shortcuts, file associations, and automatic Python/7-Zip installation via `winget`).

Or launch straight from the repository via **`aurora-borealis.bat`**.

---

<a id="file-formats-shortcuts--development"></a>
<p align="center">
  <img src="docs/banners/section-dev.svg" alt="File Formats, Shortcuts and Development" width="900" />
</p>

### Supported File Formats

| Extension | Description |
| :--- | :--- |
| `.dnd5e` | D&D 5e (2014) character sheet (compatible with legacy Aurora Builder files) |
| `.dnd55e` | D&D 5.5e (2024) character sheet |
| `.dndcomp` | Standalone companion, familiar, mount, or sidekick sheet |
| `.aurorapack` | Portable character bundle including referenced custom homebrew XMLs |
| `.xml` / `.index` | Aurora content & homebrew element packs |

### Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl+N` | New Character |
| `Ctrl+O` | Open Character / Companion / Bundle |
| `Ctrl+S` | Save |
| `Ctrl+Shift+S` | Save As |
| `Ctrl+Z` | Undo |
| `Ctrl+Y` / `Ctrl+Shift+Z` | Redo |
| `Ctrl+P` | Export PDF |

### Data & Configuration Paths

- **Linux**: `~/.local/share/aurora-borealis/` and `~/.config/aurora-borealis/config.json`
- **Windows**: `%LOCALAPPDATA%\Aurora Borealis\` and `%APPDATA%\Aurora Borealis\config.json`
- **Characters**: `<OS Documents>/Aurora Borealis/Characters/`

<a id="running-tests"></a>

### Running Tests

```bash
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -p "test_*.py" -v
```
