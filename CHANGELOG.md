# Changelog

All notable changes to this project are written down in this file. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The registry
program and the browser extension are released together under one version
number.

## [0.18.0] - 2026-12-15

### Added

- **macOS.** ChemLinker runs on a Mac with Apple silicon (M1 or newer) and
  macOS 14 or newer: `sh install.sh` in Terminal, then the extension in
  Firefox ESR or Chrome as on Windows. See "Install on a Mac" in the README.
  Not available on a Mac: names from ChemDraw, the MestReNova add-on and the
  other functions that control ChemDraw or Word directly.
- **ChemResolver on a Mac.** "Capture reaction" can be installed on a Mac
  too. It uses the same versions as on Windows, except torch (the Mac build)
  and Pillow (10.4.0, the oldest that exists for a Mac). On an Intel Mac or
  macOS older than 14 the installer says so and leaves it out.
- The automatic tests run on macOS as well as Windows, and a second workflow
  installs ChemLinker with ChemResolver on a Mac with `install.sh` and reads
  test pictures with it.

### Fixed

- NMR folders on a Mac or Linux (paths like `/Volumes/NMR`) were refused as
  "not an absolute folder path".
- On macOS and Linux, `install.sh` builds the Python environment on uv's own
  Python in the project folder, as on Windows, never on a Python that
  Homebrew or the system updates (an update of that Python would have broken
  the installation). On an Intel Mac, or a Terminal running under Rosetta, it
  stops at once and says why.

### Upgrading from 0.17.0

- On Windows, double-click `update.cmd`. Nothing changes for an installed
  ChemResolver: it stays installed and up to date.

## [0.17.0] - 2026-12-15

### Changed

- **Installing and updating no longer need Node.js.** The installer downloads
  the ready-made extension of its version from the Releases page (about 1 MB,
  once) and sets it up for your ELN address, also for an address other than
  the default. Nothing is built on your PC.
- **The update downloads the new version itself.** Double-click
  `update.cmd`: when the Releases page has a newer version, it is downloaded,
  unpacked over the program folder and installed, extension included. Your
  data, the Python environment and the saved ELN address are kept. A folder
  cloned with git is still updated with `git pull`.
- To install, download **Source code (zip)** of the newest release from the
  Releases page (no longer the ZIP of the main branch).

### Upgrading from 0.16.1

- If you installed from a downloaded ZIP, get this version once by hand:
  download **Source code (zip)** of release 0.17.0 from the Releases page,
  unpack it over your program folder (replace the files) and double-click
  `update.cmd`. From then on `update.cmd` fetches new versions itself.
- If you cloned with git, run `update.cmd` as usual.
- Node.js can be uninstalled if you installed it only for ChemLinker.

## [0.16.1] - 2026-12-15

### Changed

- **NMR folders are added with a button.** The NMR settings list the folders
  to check, each with a **Remove** button, and an **Add folder** field (paste
  a path from the Explorer address bar, press **Add folder** or Enter). Each
  change is saved at once and a new folder is checked right away. No folder
  is set by default. The settings stay open while you add folders.
- **A single captured molecule opens in ChemDraw on its own.** In Capture
  reaction, **Open in ChemDraw** no longer asks you to make a molecule a
  reactant or product first: when there is no reaction step (you chose
  **A single molecule**, or no molecule has a role), the molecules are drawn
  side by side without an arrow, in a file named `molecule_<time>.cdxml`.

## [0.16.0] - 2026-12-14

### Added

- **Raw NMR data: which Bruker dataset belongs to which experiment.** A new
  **NMR** view in the catalogue lists the Bruker datasets of your NMR
  folders (the spectrometers' data folders and your own) together with the
  ELN experiment they were measured for. The experiment is found from the
  text typed on the spectrometer: a title such as "Nummer ABC-017-FC2-A1-8"
  belongs to ABC-017. The code must be your acronym, a hyphen and the number
  ("ABC017" without the hyphen is not read as a code). Datasets without a
  code are not shown. Each row shows the dataset, its spectra (1H, 13C, 2D),
  the folder, the solvent, the measuring date, the title, the compounds of
  that experiment (click to open one) and a **Copy path** button. A search
  box filters the table.
- **The folders are checked each time the catalogue opens.** The check runs
  in the background, in a program of its own, so the page stays usable and
  closing the browser does not stop it. Each dataset is read once and then
  remembered in `nmr_index.sqlite` next to the registry, also after a
  restart; later checks only read new datasets and take seconds. A dataset
  younger than a day is read again at each check, so a 13C measured later
  into the same dataset still appears. A folder that cannot be reached (for
  example a network drive away from work) is reported, and the others are
  still read.
- **Command line:** `compound-registry nmr set --acronym ABC --folder PATH`
  (repeat `--folder`), `nmr scan` and `nmr list`.

### Upgrading from 0.15.1

- Run `update.cmd`, install `chemlinker-0.16.0-firefox.xpi` (or the Chrome
  package) and restart the browser.
- Open the **NMR** view, enter your ELN acronym and your NMR folders (one per
  line) and press **Save**. The first check reads every dataset of the
  folders once: on a network drive with thousands of datasets this takes
  tens of minutes, in the background.

## [0.15.1] - 2026-12-14

### Changed

- **Bold analysis names in the SI.** In the Word and LaTeX SI, each data line
  starts with the name of the analysis in bold: "Yield:", "Rf:", "Aspect:",
  "Mp:", "HRMS:", "IR", the rotation symbol [α]D and the head of an NMR
  report ("¹H NMR", "¹³C NMR").

### Fixed

- **Squashed schemes in the Word SI.** A scheme wider than the text column
  was made narrower but kept its height, so it looked squeezed sideways. It
  is now scaled down with its proportions kept.

## [0.15.0] - 2026-12-14

### Added

- **Supporting information (SI) in Word and LaTeX.** The registry writes the
  experimental part of a paper's SI from the compounds marked "for_publi",
  simplest first (a compound always comes after the compounds it is made
  from). Each entry has:
  - a heading with the compound's name and label;
  - a reaction scheme drawn by ChemDraw from the stored reaction. The
    starting materials are drawn, the reagents (with equivalents) are written
    above the arrow, and the solvents, temperature and reaction time below it;
  - the ELN procedure, word for word. Compound IDs and the ELN numbers of
    other SI compounds in it are written as their labels;
  - the data lines: Yield, Rf, Aspect, Mp, [α]D, ¹H/¹³C NMR (from the
    MestReNova reports), IR and HRMS (calculated and found m/z).
- **SI view in the catalogue.** A new **SI** view lists the entries in SI
  order and shows what is still missing for each one, in red. There you can:
  - edit the labels (S1, S2, …; "-rac" is added for racemic compounds);
  - replace the procedure text or go back to the ELN text;
  - preview the data lines;
  - export to Word, LaTeX or both.
- **Choice of NMR spectra.** On a compound's page, each 1D spectrum gets a
  **Use for publication** box. By default the SI uses the ¹³C spectrum of the
  for_publi batch and the other spectra of the same MestReNova document.
- **The SI folder** (`<registry home>\SI`) holds `si.docx`, `si.tex`,
  `labels.tex` and one ChemDraw file per scheme in `schemes\`.
  - In Word, each scheme is an embedded ChemDraw object: double-click it to
    edit it in ChemDraw.
  - For LaTeX, each scheme is a PDF made from its ChemDraw file, and
    `\cmpd{<compound ID>}` writes a compound's label.
  - A scheme file you edited in ChemDraw is kept on the next export, and its
    PDF is made again.
  - Command line: `compound-registry si list` and
    `compound-registry si export [--format docx|latex|both] [--open]`.

## [0.14.0] - 2026-12-14

### Added

- **"for_publi": characterisation data for a publication.** A product card in
  the panel that has a compound ID gets a **for_publi** tick box. Ticked, it
  shows a form whose fields are saved automatically in the registry (the ELN
  is not changed):
  - HRMS: method (ESI, APCI, EI), ion type (five positive, five negative) and
    the found m/z. The formula of M, the ion's formula, the calculated m/z
    and the deviation in ppm are shown beside them.
  - Rf with up to three eluent solvents and their ratio.
  - IR peaks.
  - Specific optical rotation [α]D (value, temperature, concentration,
    solvent), only for a chiral compound. For an achiral, racemic or
    undefined stereo variant it is greyed with the reason.
  - Appearance (physical state and color) and melting point, which is only
    required for solids.

  Only one batch of a stereo variant can be marked. On the card of another
  batch the tick box is greyed and names the batch and experiment that hold
  it. Unticking keeps the data.
- **Publication table in the catalogue.** A new **Publication** view lists
  every marked batch in a sortable table: entered data in green, missing data
  in red (saying what is missing), not required in grey. It has a filter,
  "Only incomplete", **Copy table** and **Download CSV**.
- Command line: `compound-registry publications [--all] [--json] [TEXT]`.

## [0.13.0] - 2026-12-14

### Added

- **"In purification" box in the MestReNova add-on.** The dialog that links a
  spectrum to a compound ID has a new box **In purification**, between
  **Crude spectrum** and **Undesired side product**. Like a crude spectrum,
  such a document is saved as `<ID>_<sample>_purif.mnova` and only the place
  of that file is stored with the compound: no PDF, no shift report and no
  parameters. **Crude spectrum** and **In purification** exclude each other;
  **Undesired side product** can be combined with either. The command-line
  listing of spectra says "in purification" for such a spectrum.
- **Compound Library: documents grouped by kind.** When a compound has
  several documents, MestReNova's **Compound Library...** shows them in the
  groups **Pure spectra**, **Crude spectra**, **In purification** and
  **Undesired side products** (empty groups are hidden), newest first in each
  group.
- **Full reaction metadata in the registry.** The stored reaction of an
  experiment now also holds the following:
  - every product row, registered or not, with its structure, amounts, both
    yields, grade and lot no.;
  - for reactants and reagents: the SMILES the ELN shows, molar mass,
    concentration, density, comment, container with its barcode, and hazard
    codes;
  - the experiment's other fields: title, carried out by, created date and
    time, journal, project, type, statuses, duration, pressure and gas;
  - the procedure, observation and background texts, and the lab-safety
    fields. Phone numbers and other contact data are never stored.

  The registry program adds the SMILES of every reactant, reagent and product
  (from its structure) and the reaction SMILES.
- **Reaction data readable in any SQLite program.** The registry file has two
  read-only views. `reaction_overview` has one row per experiment, and
  `reaction_components` has one row per reactant, reagent, product and
  solvent. A product row has `registered` = 1 and its compound ID when it has
  one, and `registered` = 0 when it has none. `compound-registry reaction`
  also prints the products (with "compound ID …" or "no compound ID"), the
  SMILES, the experiment's details and the procedure.

### Changed

- Reactions already stored keep their content. They get the new data the
  next time their experiment is opened in its saved state with the extension.
  Until then, the new columns of the views are empty for them.

## [0.12.2] - 2026-11-26

### Fixed

- **Capture reaction: molecules that ChemResolver skipped are now found.**
  A number printed in front of a molecule, such as the coefficient "1"
  between the arrow and the product, could make ChemResolver take the number
  for the molecule's label and skip the molecule itself, so the step showed
  "Products: None". ChemResolver now checks for such a molecule before it
  closes the products, and also reads any drawing it left out entirely. A
  recovered molecule gets its role from where it is drawn relative to the
  arrow; one that cannot be placed is listed under "Not used in a reaction".
  On 105 test schemes nothing that was found before is lost and 6 gain
  their missing product; a scheme like amine + 0.5 glyoxal giving "1" a
  bis-imine now returns all three molecules with the right roles.
  Recognition of such a scheme takes a few seconds longer (about 15 s
  instead of 9 s here).
- **Capture reaction: very small text at the arrow is read.** Text about
  10 pixels high in the capture came back empty, so the Conditions box
  stayed empty. Such text is now read a second time, enlarged. A lone
  compound number found that way is not put into the conditions.
- A very large capture no longer makes the recognition slow or
  memory-hungry: the search for left-out drawings works on a reduced copy
  above about 4 million pixels.

### Upgrading from 0.12.1

- Run `update.cmd`, then restart the browser so that it starts the new
  program. ChemResolver does not have to be installed again.
- The extension did not change: the 0.12.2 `.xpi` only carries the new
  version number, so installing it is optional.

## [0.12.1] - 2026-11-25

### Fixed

- **Capture reaction: structures are redrawn in the shape of the picture.**
  A recognised molecule used to get a fresh, often cramped layout. It now
  keeps the orientation and shape of the drawing you selected, so card and
  picture can be compared at a glance. A new layout is only made when the
  drawing cannot be used.
- **Capture reaction: stereocentres are drawn with their wedge or hash.** The
  drawing on the card, in the editor and in ChemDraw always says the same as
  the SMILES next to it.
- **Capture reaction: the SMILES line is readable.** It wraps inside its box
  next to the Copy button instead of being cut off.
- **Capture reaction: a selection around a single structure** in the Reaction
  mode now gives that molecule instead of "No molecule was found".
- Smaller drawing fixes: labels such as NH2 no longer overlap a neighbouring
  label, R groups are shown as R1, R2 without a stray number, groups written
  out from an abbreviation no longer cross the rest of the molecule.
- The optional part is now called **ChemResolver** in every text.

### Upgrading from 0.12.0

- Install `chemlinker-0.12.1-firefox.xpi` and restart the browser.

## [0.12.0] - 2026-11-24

### Added

- **Capture reaction: read a drawn reaction scheme from the screen.** Click
  the ChemLinker button in the browser's toolbar and choose **Capture
  reaction** (or press Alt+Shift+R). The extension takes a picture of the tab
  you are looking at (a paper, a PDF, a slide) and shows it on a page of its
  own. Drag a box around the scheme and press **Recognise**. You get every
  molecule as SMILES and as a structure you can edit, which molecules are
  reactants, products or drawn over the arrow, the reaction SMILES, the text
  at the arrow, **Copy all**, and **Open in ChemDraw**, which draws the
  reaction as you corrected it. A switch reads a single molecule instead of
  a reaction. Everything runs on your PC with open-source programs
  (RxnScribe, MolScribe, EasyOCR); no picture, structure or text is sent
  anywhere, the picture is kept in memory only, and no registry is needed.
- **The result is a draft to check.** About 9 of 10 molecules are read
  correctly from a clean drawing and about 7 of 10 from a figure in a paper;
  a wrong answer often looks plausible, and the text at the arrow is often
  misread. The page shows the picture with numbered boxes next to the redrawn
  structures and marks what deserves a second look (stereo and double-bond
  geometry, salts, isotope labels, unusual elements, placeholders, a low
  score of the program, two readings that disagree). You can correct every
  structure in the built-in editor, change roles and steps, add or remove
  molecules and edit the text.
- **Each structure is redrawn the way the picture shows it,** so you can
  compare the two at a glance: the same orientation, the same atoms left,
  right, up and down, evened out to regular rings and equal bonds. A group
  the picture abbreviates (Boc, OTf, Ph) is drawn out from where its label
  stands. Every stereocentre is drawn with a wedge that says what the SMILES
  on the same card says, on the bond the picture has wedged where that is
  possible; the structure editor and **Open in ChemDraw** get the same
  drawing. Only a structure whose drawing cannot be used gets a fresh layout.
- **`compound-registry install-recognition`** installs the part this needs.
  It is optional and large (about 2.8 GB in
  `%LOCALAPPDATA%\CompoundRegistry\recognition`, about 2.5 GB of memory while
  it runs, no graphics card needed). The installer asks
  `Install ChemResolver (about 2.8 GB)?` (default no; `--recognition yes|no`
  answers in advance, `--yes` never installs it, an update refreshes an
  existing one). The
  internet is needed for this command only; the model files are checked
  against known checksums. The command can be interrupted and repeated,
  `--models-from <folder>` uses model files you already have, `--uninstall`
  removes the part (only what the command itself created), and `doctor`
  shows whether it is installed. Run it again after an update of ChemLinker
  that changes the recognition programs, or after moving the ChemLinker
  folder; the capture page says when that is needed. The registry program's
  own environment is not changed.
- **Spectra of undesired side products in the MestReNova add-on.** Under the
  **Crude spectrum** box, the dialog that links a spectrum to a compound ID
  has a box **Undesired side product**. With the box ticked, the document is
  saved into the compound's folder as `<ID>_<sample>_side.mnova`
  (`..._crude_side.mnova` with both boxes ticked) and, as for a crude
  spectrum, only the place of that file is stored with the compound: no PDF,
  no shift report and no parameters. The catalogue lists it under
  **Undesired side product** with its path and nothing else.

### Changed

- **The toolbar button opens a small menu** with **Capture reaction** and
  **Open compound catalogue**. Before, a click opened the catalogue directly.
- **The extension asks for one more permission, `activeTab`.** It lets the
  extension take a picture of the tab you are looking at, and only at the
  moment you choose **Capture reaction** or press its shortcut. It gives no
  access to other tabs or to the content of web pages, and the extension
  still runs on the ELN address only.
- **ChemDraw routes:** a double bond whose geometry is not known is drawn as
  a wavy double bond instead of a definite E or Z, and a long line at an
  arrow without commas is wrapped at spaces.

### Updating from 0.11.0

Run `update.cmd` (or `install.cmd`), install the 0.12.0 extension in the
browser and restart the browser, so that it starts the new program. The
registry itself does not change. To use **Capture reaction**, run
`.venv\Scripts\compound-registry.exe install-recognition` once in the
project folder; everything else works without it. In Chrome, **Capture
reaction** does not work for a tab in an Incognito window.

## [0.11.0] - 2026-11-23

### Added

- **Crude spectra in the MestReNova add-on.** The dialog that links a
  spectrum to a compound ID has a box **Crude spectrum**. With the box
  ticked, the document is saved into the compound's folder as
  `<ID>_<sample>_crude.mnova` and only the place of that file is stored with
  the compound: no PDF, no shift report and no parameters. The catalogue
  lists it under **Crude spectrum** with its path and nothing else. To turn a
  crude spectrum into a full one, link the document again with the box
  unticked and use **Save Report and PDF to Compound**.

### Changed

- **The project is now called ChemLinker.** The browser extension, the
  panel in the ELN, the MestReNova menu (**Scripts > ChemLinker**) and the
  messages use the new name, and the extension packages are named
  `chemlinker-<version>-firefox.xpi` and `chemlinker-<version>-chrome.zip`.
  What you type and what is stored keep their names: the command is still
  `compound-registry`, and the data folder, the IDs and the registration with
  the browsers do not change.

### Updating from 0.10.0

Run `update.cmd` (or `install.cmd`), which also brings the MestReNova add-on
up to date, restart MestReNova and install the 0.11.0 extension in the
browser. The registry itself does not change.

## [0.10.0] - 2026-11-19

First public release.

### Added

- **Permanent compound IDs.** Every compound gets an ID `CORE_STEREO_BATCH`,
  starting with three capital letters chosen when the registry is created (for example
  `ABC000042_01_003`). Stereoisomers share the `CORE` number; salts, solvates
  and isotopically labelled compounds are compounds of their own. An ID is
  never reused; a wrong ID is retired, not deleted.
- **Panel in the Sciformation ELN** (Firefox 140+ and Chrome 120+). It
  detects the products of the open experiment, looks them up and creates IDs
  with one click. It warns about stereo that an ID would not distinguish and
  asks before it creates anything. A manual input (paste or drop a structure)
  is there for cases the page cannot be read.
- **Compound catalogue** in the extension's own page: search by ID, name,
  formula, ELN number, SMILES, InChI or a drawn structure; details with
  batches, experiments, stereo variants, spectra and files.
- **Names from ChemDraw** (Windows, ChemDraw desktop): the name of a
  compound on request, or typed by hand.
- **Yields**: the yield of each product is stored with its ID; a table of all
  yields with CSV download.
- **Synthesis routes**: the reactions that led to a compound are stored from
  the ELN and drawn as a ChemDraw file, with the choice of the starting
  material per step.
- **MestReNova add-on** (Windows): link a spectrum to a compound ID, save the
  MestReNova document, a PDF and the multiplet report into the compound's
  folder, paste the structure onto the spectrum, browse the compound library.
- **Bulk import** from the experiment list exported by the ELN (CSV), with a
  check-only run and a report.
- **Compound folders**: one folder per compound and stereo variant, with the
  structure as a `.mol` file.
- **Safety of the data**: automatic, verified backups with retention; a
  journal of every issued ID outside the database, which blocks new IDs after
  an old backup was restored until `compound-registry recover` has run; a
  check of all stored structures when the chemistry library changes.
- **Guided installation** (`install.cmd` / `install.ps1` / `install.sh`,
  `compound-registry setup`) and **update** (`update.cmd` / `update.ps1` /
  `update.sh`) for the current user, without administrator rights. A
  `--dry-run` option prints what would be done.
- **ELN address as a setting**: the extension can be built for any
  Sciformation served over https at the root of its host. The default is
  `https://sciformation.chemie.unibas.ch`.
- **Command-line tool** `compound-registry`: `doctor`, `host-status`,
  `backup`, `recover`, `retire`, `export` (CSV, SDF), `compounds`, `lookup`
  and more.
- Ready-made extension packages for the default ELN address on the GitHub
  Releases page.

### Upgrading from an earlier private build

If you used this program before it was published, your registry is kept as it
is. Do this once:

1. Close Firefox, Chrome and MestReNova.
2. Put the new project folder in place and run `install.cmd` (not
   `update.cmd`). Give the data folder of your existing registry; the
   installer shows it as the default when the browser was set up for it. Do
   not create a new registry. If the new project folder is not the old one,
   the installer asks `Let this installation take over?`; answer yes.
3. Install the new extension in the browser and reload the ELN tabs.

What changes:

- **Version numbers.** Program and extension now share one version, 0.10.0.
  Earlier builds had separate numbers. The panel warns when the two come from
  different releases.
- **Package file names.** The Firefox package is now
  `extension/artifacts/compound-registry-<version>-firefox.xpi` (it was
  `compound-registry-<version>.xpi`). The Chrome package
  `compound-registry-<version>-chrome.zip` is new.
- **The registry gets an identity.** The first time the new program writes to
  your registry, it stores a `registry_id` in the database and appends a copy
  of each existing line of the issued-ID journal (`issued-ids.jsonl`, in the
  data folder and in the backup folder) that names this `registry_id`. Nothing
  else changes, and no step by hand is needed. Older backups and journal
  lines of the same registry are recognised as its own.
- **One backup folder per registry.** If two registries were pointed at the
  same backup folder, creating IDs is now refused with a message that says so
  (`journal_shared`). Give each registry its own `[backup] folder` in
  `config.toml`.
- **MestReNova add-on.** An add-on installed by an earlier build is refused
  with a message that it is outdated. The installer brings it up to date when
  you answer yes to its MestReNova question (or run
  `python -m compound_registry.mnova install`). Restart MestReNova afterwards.
- **Installer options.** `install.ps1` no longer has `-DefaultHome`; the
  installer always records the data folder you choose. `-RegistryHome`,
  `-CreateRegistry`, `-Browser` and `-Force` still work. Without `-Browser`
  the installer now asks, instead of setting up Firefox only.
- **ID format of new registries.** A new registry accepts only letters, `_`,
  `-` and `.` around the numbers of its ID format, because IDs are also
  folder names. Existing registries keep their format.
- `chrome-extension.md` was replaced by `docs/browsers.md`.

[0.12.0]: https://github.com/smalljet-lab/ChemLinker/releases/tag/v0.12.0
[0.11.0]: https://github.com/smalljet-lab/ChemLinker/releases/tag/v0.11.0
[0.10.0]: https://github.com/smalljet-lab/ChemLinker/releases/tag/v0.10.0
