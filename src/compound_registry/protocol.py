"""Native-messaging protocol between the browser extension (Firefox and Chrome)
and the host.

This module is the CONTRACT. ``extension/src/shared/protocol.ts`` mirrors it;
change both together and bump :data:`PROTOCOL_VERSION` for anything that is not
purely additive. It contains no I/O: ``host.py`` does the framing and calls the
service, this module only says what a valid request is and what goes back.

Framing (native messaging)
--------------------------
Each message is one JSON document encoded as UTF-8, preceded by its byte length
as an unsigned 32-bit integer in NATIVE byte order. The host reads frames from
binary stdin and writes frames to binary stdout until stdin reaches EOF.
Nothing but frames may ever reach stdout.

The browser refuses messages from the host that are larger than 1 MB, so every
response must be at most :data:`MAX_RESPONSE_BYTES`. The host refuses requests
larger than :data:`MAX_REQUEST_BYTES`.

Request
-------
``{"id": <text or integer>, "v": 1, "op": "<name>", "params": {...}}``

* ``id``     chosen by the extension, echoed in the response. Text of 1..64
             characters or a non-negative integer.
* ``v``      :data:`PROTOCOL_VERSION`. Any other value is answered with
             ``protocol_mismatch``, except for ``ping`` (which reports the
             host's version so the extension can explain the mismatch).
* ``params`` an object; unknown keys are refused (``bad_request``).

Response
--------
``{"id": <echoed id or null>, "ok": true,  "result": {...}}``
``{"id": <echoed id or null>, "ok": false, "error": {"code": "...", "message": "...", ...}}``

``id`` is null when the request's id could not be read. ``error`` is
``RegistryError.to_dict()`` for registry errors (so ``slot_conflict`` carries
``existing_id``) or one of :data:`HOST_ERROR_CODES`.

Operations
----------
``ping``      params ``{}``
              result: :data:`PING_RESULT_KEYS` - the keys of
              ``RegistryService.doctor()`` listed there, plus
              ``protocol_version``, ``host_version``, ``home_source``
              (one of :data:`HOME_SOURCES`) and ``mode_options``.

``analyze``   params: one of ``molfile`` / ``smiles``; optional ``mode``,
              ``experiment_ref``, ``product_index``.
              result: ``RegistryService.analyze(..., with_svg=True)`` verbatim.
              Read-only.

``register``  params: one of ``molfile`` / ``smiles``; ``mode`` (optional);
              ``experiment_ref`` and ``product_index`` (required);
              ``experiment_code``, ``experiment_url`` (optional);
              ``confirm`` (required): ``{"inchikey": ..., "stereo_mode": ...,
              "key_digest": ...}`` copied from the ``structure`` of the
              analysis the user looked at;
              ``accept_ignored_stereo`` (optional): the exact
              ``structure.ignored_stereo`` texts the user accepted.
              The host re-analyses the structure and refuses with
              ``confirmation_mismatch`` (nothing written) unless all three
              values equal ``confirm``. ``key_digest`` is the decisive one: it
              covers exactly the keys that select the CORE_STEREO (see
              ``service.key_digest``); the other two make the refusal
              explainable. ``ignored_stereo`` counts as
              accepted only when the accepted list equals it as a set.
              result: ``RegistryService.register(..., source="extension")``
              verbatim.

``retire``    params: ``id`` (the full ID), ``reason`` (non-blank).
              result: ``RegistryService.retire`` verbatim.

``find``      params: ``id`` - a full ID, a ``CORE_STEREO`` or a ``CORE`` number.
              result: ``RegistryService.find_by_id(..., with_svg=True)``
              verbatim: every batch, and so every experiment, of that
              compound. Read-only. ``not_found`` when nothing matches.

``compounds`` params, all optional: ``text`` (one line of search text);
              at most one of ``molfile`` / ``smiles`` (a drawn query
              structure) with ``match`` (one of :data:`MATCH_MODES`, default
              ``substructure``); ``order`` (one of :data:`ORDERS`, by CORE
              number, default ``asc``); ``offset`` (default 0) and ``limit``
              (1..:data:`MAX_PAGE_SIZE`, default :data:`DEFAULT_PAGE_SIZE`).
              result: ``RegistryService.compounds(..., with_svg=True)``
              verbatim: the registered compounds, ONE ENTRY PER CORE with its
              stereo variants, optionally filtered, one page at a time.
              Read-only. See "Compound search" below.

``set_name``  params: ``core_stereo_id`` (a registered ``CORE_STEREO``) and
              ``name`` (required key: one line of text, or null to remove the
              stored name).
              result: ``RegistryService.set_name`` verbatim. ``not_found``
              when no such stereo variant exists.

``generate_name`` params: ``core_stereo_id`` (a registered ``CORE_STEREO``);
              ``replace`` (optional true/false, default false: an already
              stored name is kept and nothing is generated).
              result: ``RegistryService.generate_name`` verbatim:
              ``{"core_stereo_id", "name", "generated", "changed", "message",
              "warnings"}``. ``name`` is the name stored after the call (or
              null); ``generated`` is true when this call got a name from the
              local naming program and stored it; otherwise ``message`` says
              in plain words why not (no naming program on this PC, the
              structure could not be named safely, a name is already stored).
              Not getting a name is never an error. ``not_found`` when no such
              stereo variant exists. The naming program gets
              :data:`NAME_GENERATION_TIMEOUT_S` seconds (usually it needs
              about 3); stopping it after that can take a few seconds more.
              The host answers one request at a time, so the limit is kept
              below the 30 s the extension waits for other operations. See
              "Names" below.

``set_yield`` params: ``id`` (a full ID); ``experiment_ref`` and
              ``product_index`` (required: the experiment and product row the
              yields were read from); ``isolated`` and ``analytical``
              (required keys: a number of percent from 0 to
              :data:`MAX_YIELD_PERCENT`, or null for "none shown").
              result: ``RegistryService.set_yield`` verbatim: ``{"id",
              "yield", "changed", "warnings"}``; ``yield`` is what is stored
              after the call (see "Yields" below), null when both values are
              null. ``not_found`` for an unknown ID; ``yield_mismatch``
              (nothing written) when the batch was not registered for exactly
              this ``experiment_ref`` and ``product_index``; ``bad_request``
              for a value that is not a number in range.

``yields``    params, all optional: ``text`` (one line; see "Yields");
              ``only_recorded`` (true/false, default false: true lists only
              batches that have a yield); ``order`` (one of :data:`ORDERS`,
              default ``asc``); ``offset`` (default 0) and ``limit``
              (1..:data:`MAX_YIELD_PAGE_SIZE`, default
              :data:`DEFAULT_YIELD_PAGE_SIZE`).
              result: ``RegistryService.yields`` verbatim: ``{"total",
              "registry_total", "offset", "limit", "items", "warnings"}``.
              Read-only. See "Yields" below.

``publication`` params: ``id`` (a full ID).
              result: ``RegistryService.publication`` verbatim: one
              PublicationState (see "Publication data" below).
              Read-only. ``not_found`` for an unknown ID.

``set_publication`` params: ``id`` (a full ID); ``selected`` (required,
              true/false: the "for_publi" tick); ``data`` (required key: a
              complete PublicationData object, or null = keep what is
              stored).
              result: ``RegistryService.set_publication`` verbatim: a
              PublicationState plus ``"changed"`` (true when anything stored
              changed). ``not_found`` for an unknown ID;
              ``publication_taken`` (nothing written) when ``selected`` is
              true while ANOTHER batch of the same stereo variant is
              selected - the error carries ``holder`` (see below);
              ``batch_retired`` (nothing written) when ``selected`` is true
              for a retired batch; ``bad_request`` for data that breaks the
              rules of "Publication data".

``publications`` params, all optional: ``text`` (one line: kept when it
              occurs, ignoring case, in the full ID, the ELN number or the
              stored name); ``selected_only`` (default true); ``offset``
              (default 0) and ``limit`` (1..:data:`MAX_PUBLICATION_PAGE_SIZE`,
              default :data:`MAX_PUBLICATION_PAGE_SIZE`).
              result: ``RegistryService.publications`` verbatim: ``{"total",
              "complete", "offset", "limit", "items", "warnings"}``; ``total``
              counts the matching rows, ``complete`` how many of them are
              complete; ``items`` are PublicationRows ordered by full ID
              (digit runs compared as numbers). Read-only.

``compound_files`` params: ``core_stereo_id`` (a registered ``CORE_STEREO``).
              result: ``RegistryService.compound_files`` verbatim: the
              compound's folder on this PC, the recorded spectra of its
              batches and the files in the folder. Read-only. ``not_found``
              when no such stereo variant exists. See "Compound folders and
              spectra" below.

``read_pdf``  params: ``core_stereo_id``; exactly one of ``name`` (a PDF
              lying directly in the compound's folder) or ``full_id`` with
              ``spectrum_key`` (the PDF recorded for that spectrum of a batch
              of this stereo variant); ``offset`` (default 0).
              result: ``RegistryService.read_pdf`` verbatim: ``{"name",
              "size", "offset", "data", "eof"}``, one piece of the file
              (``data`` is base64 of at most :data:`PDF_CHUNK_BYTES` bytes
              starting at ``offset``). Read-only. ``not_found`` for an unknown
              stereo variant or spectrum; ``file_unavailable`` when there is
              no such file, it is not a PDF, or it is larger than
              :data:`MAX_PDF_BYTES`. See "Compound folders and spectra".

``set_reaction`` params: ``experiment_ref`` (required), ``experiment_code``,
              ``experiment_url`` (optional), ``reaction`` (required): what the
              experiment page shows about the reaction (see "Reactions").
              result: ``RegistryService.set_reaction`` verbatim:
              ``{"experiment_ref", "changed", "updated_at", "warnings"}``.
              ``not_found`` when no batch (active or retired) of the registry
              was made in that experiment: only experiments that produced a
              registered compound are stored.

``route``     params: ``core_stereo_id`` (a registered ``CORE_STEREO``),
              ``open`` (default true).
              result: ``RegistryService.route`` verbatim (see "Synthesis
              routes"). Writes one new ChemDraw file into the compound's
              folder and, when ``open`` is true, asks Windows to open it (with
              ChemDraw). Never overwrites a file. ``not_found`` when no such
              stereo variant exists.

``set_limiting`` params: ``experiment_ref`` (required), ``row`` (required:
              the reactant row, 1..999, that is the starting material "SM" of
              this experiment's run line, or null = automatic again).
              result: ``RegistryService.set_limiting`` verbatim:
              ``{"experiment_ref", "row", "name", "changed", "warnings"}``
              (``name`` = that reactant's name, null for automatic).
              ``not_found`` when no reaction is stored for the experiment;
              ``invalid_argument`` when it has no reactant in that row. See
              "Synthesis routes".

``recognition_status`` params: ``start`` (optional true/false, default
              false).
              result: ``{"installed", "state", "detail"?, "load_seconds"?}``
              (see "Capture reaction"). With ``start`` true the host starts
              the recognition worker when it is installed and answers at
              once; the models load in the background. Never an error for
              "not installed". No registry needed.

``recognize`` params: ``image`` (required: base64 of a PNG, at most
              :data:`MAX_IMAGE_BASE64_CHARS` characters), ``mode`` (required:
              one of :data:`RECOGNITION_MODES`).
              result: ``{"width", "height", "molecules", "reactions",
              "unassigned", "seconds", "warnings"}`` (see "Capture
              reaction"). ``recognition_not_installed``,
              ``recognition_failed`` or ``image_invalid`` otherwise. The host
              answers within :data:`RECOGNIZE_TIMEOUT_S` seconds. No registry
              needed.

``describe_structures`` params: ``structures`` (required: a list of 1 to
              :data:`MAX_DESCRIBE_STRUCTURES` objects, each with exactly one
              of ``molfile`` / ``smiles``).
              result: ``{"structures": [{"smiles", "warnings"}, ...]}``, one
              entry per structure sent, in the same order: the canonical
              SMILES from the registry's RDKit (null when unreadable) and the
              molecule warning codes that can be told from one structure
              alone. A structure that cannot be read is never an error: its
              entry is ``{"smiles": null, "warnings": ["unparsable"]}``. No
              registry needed.

``reaction_to_chemdraw`` params: exactly one of ``steps`` (a list of 1 to
              :data:`MAX_CHEMDRAW_STEPS` steps) and ``molecules`` (a list
              of 1 to :data:`MAX_CHEMDRAW_MOLECULES` molfiles, drawn alone,
              without an arrow); see "Capture reaction".
              result: ``{"path", "opened", "message"?}``: the ChemDraw file
              (CDXML) written into the user's temporary folder, whether the
              PC was asked to open it, and, when not, why. No registry
              needed.

Display-only additions (protocol version unchanged, purely additive)
--------------------------------------------------------------------
* ``folder`` in ``register``: ``{"path", "created"}``, the compound's folder
  on this PC (``created`` true when this call made it), or null when no
  folder could be made (then ``warnings`` says why). ``files_folder`` in
  ``ping``: the folder that holds the compound folders (text), or null.
* ``yield`` on every batch object of ``analyze`` (``batches``,
  ``slot_conflict``), ``register`` and ``retire`` (``batch``) and ``find``
  (``variants[].batches``, ``experiments[].batches``): the stored yield
  ``{"isolated", "analytical", "updated_at"}`` or null. See "Yields".
* ``structure.properties`` in ``analyze`` / ``register`` and
  ``variants[].properties`` in ``find``: ``{"sum_formula", "mol_weight",
  "exact_mass", "composition": [{"element", "percent"}, ...]}`` or null when
  they cannot be computed. All fragments of the structure together (a salt
  counts with its counter-ion, like the ELN's own MW). ``mol_weight`` is the
  average molar mass in g/mol (3 decimals), ``exact_mass`` the monoisotopic
  mass (5 decimals), ``composition`` the mass percentages (2 decimals) in the
  element order of ``sum_formula`` (Hill). Never part of any key.
* ``name`` in ``analyze`` (top level) and on every variant in ``find``: the
  name stored for that ``CORE_STEREO`` as ``{"text", "updated_at",
  "source"}``, or null (also null while the compound is not registered).
  ``source`` is one of :data:`NAME_SOURCES`. ``find`` variants also carry
  ``inchi``.
* ``name_generator`` in ``ping``: ``{"available": true/false, "label": text
  or null}``: whether a local naming program was found on this PC and what
  to call it ("ChemDraw"). Found does not mean it will work (licence).

Names
-----
A name (meant for the IUPAC name) is text stored per ``CORE_STEREO``. It is
an annotation: it is not part of any key, may be changed or removed at any
time, and every change is recorded in the registry's event log.

A name comes from one of two places (``source``):

``user``      typed or pasted by the user (``set_name``).
``chemdraw``  generated by the ChemDraw desktop program installed on the same
              PC (``generate_name``). The host starts its own hidden ChemDraw,
              hands it the structure, reads the name back and closes it;
              a ChemDraw window the user has open is not touched, and nothing
              leaves the PC. RDKit cannot name structures, and no online
              naming service is ever used.

A generated name is stored only when it can be trusted: the structure
ChemDraw read back must be the registered one (same standard InChI), and the
name must say what the registry's stereo variant says ("rac-" for a racemate,
"rel-" for relative stereo, neither for the others). Variants this cannot be
checked for (mixed AND/OR groups, chiral axes) are not named automatically.
Editing a generated name makes it a ``user`` name.

Yields
------
A yield belongs to one batch, that is to one product of one experiment (one
full ID). Two values can be stored, both in percent as the ELN shows them:
``isolated`` and ``analytical``; each is a number or null. The stored object
is ``{"isolated", "analytical", "updated_at"}``; a batch for which both are
null has no yield (null). Like a name, a yield is an annotation: it is not
part of any key, it is not written to the issued-ID journal, it may change at
any time, and every change is recorded in the registry's event log.

The registry mirrors the ELN. The extension reads the two yield fields of a
product row while the experiment is shown read-only (the saved state, never a
half-typed value) and sends ``set_yield`` whenever they differ from what is
stored, also when the ELN shows none any more (both null: the stored yield is
removed). The host rounds a value to two decimals. ``experiment_ref`` and
``product_index`` are a guard, not a lookup: a yield read from another
experiment or another product row is never stored for this ID.

``yields`` lists the batches of the registry, ONE ROW PER BATCH (retired ones
included), each with its experiment and its yield (null when none is
recorded), ordered by ELN number (digit runs compared as numbers, so ABC-9
comes before ABC-10; batches without an ELN number last, by their internal
key), then by product number. A row is ``{"experiment_ref",
"experiment_code", "experiment_url", "product_index", "full_id",
"core_stereo_id", "name", "yield", "created_at", "retired"}``; ``name`` is the
text of the name stored for the stereo variant, or null. ``text`` keeps a row
when it occurs (ignoring case) in the row's ELN number, full ID or name, or
equals its internal experiment key. ``total`` counts the rows that match,
``registry_total`` every batch.

Publication data
----------------
"for_publi" marks the ONE batch of a stereo variant whose characterisation
goes into a publication, and holds that characterisation. It is typed by the
user in the panel's card of a product that has an ID; the ELN has no such
fields and nothing is written back to it. Like a yield it is an annotation:
not part of any key, not in the issued-ID journal, may change at any time,
every change recorded in the event log (``publication_set``, whose details
name the full ID, ``selected`` and the SHA-256 of the stored data JSON).

At most one batch per CORE_STEREO is selected (enforced by the registry).
Unticking keeps the stored data (ticking again shows it again) and frees the
stereo variant for another batch. A retired batch is never counted as the
holder: ticking another batch while the holder is retired first unselects the
retired one (its own ``publication_set`` event).

PublicationData (every key required, values may be null; text is one line
unless said otherwise, at most :data:`MAX_PUBLICATION_TEXT` characters)::

    {"hrms": {"method": one of HRMS_METHODS | null,
              "ion": one of HRMS_ION_KEYS | null,
              "found": number (m/z, 0 < x <= MAX_MZ) | null},
     "rf": {"value": number (0 < x <= 1) | null,
            "eluent": [{"solvent": text (non-blank), "ratio": number (> 0, <= 1000) | null}, ...]},
                                            # 0..MAX_ELUENT_SOLVENTS rows, solvents distinct (ignoring case)
     "ir": text (MAX_IR_TEXT, line breaks allowed) | null,   # e.g. "2957, 1601, 1462, 1363 cm-1"
     "rotation": {"value": number (|x| <= MAX_ROTATION) | null,          # [alpha]D, deg
                  "temperature": number (-100..200, deg C) | null,
                  "concentration": number (0 < x <= 100, g/100 mL) | null,
                  "solvent": text | null},
     "appearance": {"state": one of APPEARANCE_STATES | null,
                    "color": one of APPEARANCE_COLORS | null},
     "melting_point": {"from": number (-100..600, deg C) | null,
                       "to": number (-100..600) | null,    # not below "from"
                       "decomposes": true/false}}

The host strips text, stores blank text as null, rounds ``found`` to 4
decimals, ``rf.value`` to 2, the others to 2, and stores the canonical JSON
(keys sorted, no spaces). The sodium D line (589 nm) is implied for the
rotation; ``concentration`` is "c" in g/100 mL.

Completeness. Each of :data:`PUBLICATION_GROUPS` gets ``"ok"``, ``"missing"``
or ``"not_required"``:

* ``hrms``: ok when method, ion and found are given.
* ``rf``: ok when value and at least one solvent are given, and with two or
  more solvents every ratio.
* ``ir``: ok when the text is given.
* ``rotation``: ``not_required`` unless the optical status (below) is
  ``chiral``; then ok when value, temperature, concentration and solvent are
  given.
* ``appearance``: ok when state and color are given.
* ``melting_point``: ``not_required`` unless ``appearance.state`` is one of
  :data:`MP_REQUIRED_STATES` (state not given yet counts as required); then
  ok when ``from`` is given.

``complete`` is true when no group is ``missing``. ``missing`` lists what is
missing as ``{"key", "group", "label"}`` objects in the order of
:data:`PUBLICATION_MISSING_LABELS` (``key`` is one of its keys, ``group`` the
part before the dot, ``label`` its value, e.g. "HRMS found m/z"). ``rf.eluent``
is missing when no solvent is given, ``rf.ratio`` when two or more solvents
are given and a ratio is not. Without stored data every group that is not
``not_required`` is missing, each with all of its keys except ``rf.ratio``.

PublicationState::

    {"id", "core_stereo_id", "experiment_ref", "experiment_code", "experiment_url",
     "product_index", "retired": bool,
     "selected": bool, "data": PublicationData | null, "updated_at": text | null,
     "status": {"complete": bool, "groups": {group: "ok"|"missing"|"not_required"},
                "missing": [{"key", "group", "label"}, ...]},
     "optical": {"status": one of OPTICAL_STATUSES, "label": OPTICAL_LABELS[status]},
     "neutral": {"formula": Hill formula of M, "monoisotopic_mass": number (6 decimals),
                 "charge": int, "fragments": int} | null,
     "holder": {"id", "experiment_ref", "experiment_code", "experiment_url"} | null,
     "warnings": [text, ...]}

``optical`` comes from ``chem.optical_activity`` on the stereo variant's
stored drawing and mode (``undefined`` with a warning when the drawing cannot
be read). ``neutral`` is M for HRMS: the largest fragment of the drawing (by
heavy atoms; ``fragments`` counts all, so a salt says 2 and the counter ion is
left out), its RDKit Hill formula without charge sign, its monoisotopic mass
and its formal charge; null (with a warning) when it cannot be computed. The
ion's m/z is computed by the extension from ``neutral`` and :data:`HRMS_IONS`:
m/z = monoisotopic_mass + sum(count * mass of each element in ``delta``)
- ``charge`` * ELECTRON_MASS (charge 1, so no division); shown with 4
decimals. ``holder`` is the OTHER non-retired batch of the same CORE_STEREO
that is selected, or null (always null when this batch itself is selected).

PublicationRow (``publications``): PublicationState without ``holder``, plus
``"name"`` (the stored name of the stereo variant or null).

Reactions
---------
A reaction belongs to one experiment (``experiment_ref``, the ELN's internal
key) and is what its page shows: reactants, reagents, solvents, temperature
and the reference amount. Like a yield it is an annotation mirrored from the
ELN: not part of any key, not in the issued-ID journal, replaced as a whole by
every ``set_reaction`` whose content differs (``changed`` false when the same
content was stored already), every change recorded in the event log
(``reaction_set``). The extension sends it right after "Create ID" and
whenever an experiment with a registered product is shown in its saved
(read-only) state and differs from what it last sent.

``reaction`` is an object with these keys (those marked "optional" may be
left out and are then stored as an empty list / null; every other key is
required, possibly null)::

    {"reactants": [Component, ...],     # the reactants grid, in page order
     "reagents":  [Component, ...],     # the reagents grid, in page order
     "products":  [Product, ...],       # optional: the products grid, in page order
     "solvents":  [{"name": text, "volume": number|null, "unit": text|null}, ...],
     "temperature": text|null,          # the "T (°C)" field as shown, e.g. "40", "rt"
     "reference_amount": {"value": number, "unit": text}|null,   # e.g. 0.701 mmol
     "amounts_shown": "actual"|"planned"|null,   # which amounts the page displayed
     "details": Details|null}           # optional: the experiment's other fields

    Component = {
     "row": 1..999,                     # position in its grid
     "name": text|null,                 # substance name as shown (no container text);
                                        # "ABC-001" when the row is a product of that experiment
     "formula": text|null, "cas": text|null,
     "source_experiment_ref": text|null,  # internal key of the experiment this row was
     "source_experiment_code": text|null, # taken from (the ELN's own link), e.g. "4110" / "ABC-001"
     "molfile": text|null,              # the row's structure; null when none or unreadable
     "actual":  Amounts|null,           # the "Actual amounts" values
     "planned": Amounts|null,           # the "Planned amounts" values
     # optional, each null when left out:
     "eln_smiles": text|null,           # the SMILES the ELN page states for the drawn structure
                                        # (one line, at most MAX_REACTION_LONG_TEXT characters)
     "mw": number|null,                 # molar mass shown (g/mol)
     "concentration": number|null, "concentration_unit": text|null,   # the "c" column
     "density": number|null,            # the "ρ" column
     "comment": text|null,
     "remaining_percent": number|null,  # the "Rem. (%)" input
     "container": text|null,            # the container line (amount, location)
     "container_code": text|null,       # the small number under it (container barcode)
     "chemical_ref": text|null,         # internal key of the ELN's chemical (CdbMolecule link)
     "hazard_codes": text|null, "h_statements": text|null, "p_statements": text|null}

    Amounts = {"eq": number|null,
               "n": number|null, "n_unit": text|null,     # amount of substance, e.g. 0.701 "mmol"
               "m": number|null, "m_unit": text|null,     # mass, e.g. 100 "mg"
               "v": number|null, "v_unit": text|null}     # volume, e.g. 1.31 "ml"

    Product = {                         # one row of the products grid, whether or
     "row": 1..999,                     # not a batch was registered for it; "row"
     "name": text|null,                 # is the product number (``product_index``)
     "formula": text|null, "cas": text|null,
     "molfile": text|null, "eln_smiles": text|null, "mw": number|null,
     "eq": number|null,
     "n": number|null, "n_unit": text|null,   # the theoretical amount ("n th")
     "m": number|null, "m_unit": text|null,   # the mass obtained
     "grade": number|null,              # the "%" column (purity, percent)
     "yield_analytical": number|null, "yield_isolated": number|null,   # percent, as shown
     "comment": text|null, "lot_no": text|null,
     "hazard_codes": text|null, "h_statements": text|null, "p_statements": text|null}

    Details = {                         # every key required, possibly null
     "title": text|null, "carried_out_by": text|null,
     "created": text|null,              # the "created" date of the experiment, as the page's
                                        # local time with its offset: "2026-11-18T18:48:23+01:00"
     "lab_journal": text|null, "project": text|null, "reaction_type": text|null,
     "reaction_status": text|null, "document_status": text|null,
     "duration": text|null,             # the "Dur. (h)" field as shown
     "pressure": text|null, "pressure_unit": text|null,
     "pressure_at_temperature": text|null, "pressure_at_temperature_unit": text|null,
     "gas": text|null, "product_retained": true|false|null,
     "procedure": long text|null, "observation": long text|null,
     "theoretical_background": long text|null,
     "safety": {"overnight": bool|null, "reflux": bool|null, "heating_stirring": bool|null,
                "vacuum_pump": bool|null, "cryostat": bool|null,
                "gas_pressure": text|null, "gas_pressure_unit": text|null,
                "room": text|null, "hood": text|null,
                "electrical_other": text|null,
                "special_risks": long text|null, "how_to_quench": long text|null,
                "notes": long text|null}|null}

Every number is finite and not negative. Texts are one line (no control
characters), at most :data:`MAX_REACTION_TEXT` characters (``eln_smiles`` at
most :data:`MAX_REACTION_LONG_TEXT`); a "long text" may
hold line breaks and tabs and has at most :data:`MAX_REACTION_LONG_TEXT`
characters; a molfile at most :data:`MAX_STRUCTURE_CHARS`; a list at most
:data:`MAX_REACTION_ROWS` items. Unknown keys anywhere are refused
(``bad_request``). Contact data the page shows (phone numbers, building) is
not part of it.

Stored as given, completed, plus what the host derives itself (never sent;
sending these keys is refused as unknown): every Component and Product gets
``"smiles"``, RDKit's canonical isomeric SMILES of its molfile (null without a
readable molfile), and the reaction gets ``"reaction_smiles"``
(``reactants>reagents>products`` from those SMILES; a reagent without SMILES
is left out; null when a reactant or product has none, or there is neither).
Reactions stored by earlier versions lack the keys added since; readers treat
a missing key as null / empty.

The registry file also holds two read-only SQL views over the stored
reactions, for reading them in any SQLite program (see sqlite_repo.py):
``reaction_overview`` (one row per experiment) and ``reaction_components``
(one row per reactant, reagent, product and solvent). In the latter a product
row has the ``full_id`` / ``core_stereo_id`` of the ACTIVE batch registered
for that experiment and product number, and ``registered`` 1; a product
without one has null IDs and ``registered`` 0.

Synthesis routes
----------------
``route`` draws how a stereo variant was made, as a ChemDraw document
(CDXML): every step that led to it, recursively, from the reactions stored
with ``set_reaction``.

* The steps making a compound C are the stored reactions of the experiments
  in which a batch of C was made (retired batches excluded), except an
  experiment where C is also one of the reactants (recovered starting
  material).
* A run (one experiment) is drawn only when its yield for C is above zero
  (isolated, else analytical). A compound without such a run ends the route.
* Runs whose reactants are the same compounds form ONE step: one arrow,
  reactants drawn left of it joined by "+", reagents written above it,
  solvents (and temperature) below it, then one line per run:
  ``"ABC-001, SM = 2.31 g, 52.4 %"`` (SM = mass of the limiting reactant).
  Reagents / solvents that differ between the runs are written on each run's
  own line instead of at the arrow.
* A reactant is a registered compound when the ELN links it to an
  experiment whose registered product has the same structure, or else when
  its structure is a registered stereo variant. Its own steps are then drawn
  before, and it is labelled with its ``CORE_STEREO``.
* The limiting reactant ("SM") of a run is the one the user chose for that
  experiment with ``set_limiting``, when that choice still applies (the
  stored reaction still has a reactant in that row with the name recorded at
  the time of the choice; otherwise a note says the choice was ignored).
  Automatic choice: among the reactants with 1 equivalent, the one whose
  amount is closest to the reference amount (within 0.5 %; a tie goes to the
  first row), else the only one with 1 equivalent, else none (then ``SM`` is
  left out). Actual amounts are used, planned ones when no actual value is
  recorded. A choice is stored per experiment beside its reaction, survives
  every later ``set_reaction``, and is recorded in the event log
  (``limiting_set``).
* Layout: a step whose reactant is the product just drawn continues the row
  from it; its OTHER reactants are then drawn ABOVE its arrow (below the
  reagent lines). ChemDraw re-reads every row by geometry; it keeps them as
  objects above that arrow (agents, the middle part of its reaction SMILES
  "A>B>C"), never as products of the previous arrow. Known limitation: a
  continued step exported from ChemDraw as SMILES/RXN lists those
  co-reactants as reagents. (The file itself also names them in the step's
  ``ReactionStepReactants``.) A step that starts a row has its reactants left of the arrow,
  joined by "+".

The result is ``{"core_stereo_id", "file", "opened", "open_message",
"steps", "experiments", "missing", "notes", "choices", "cdxml",
"warnings"}``:

``file``         ``{"path", "name"}`` of the file written (a new name each
                 time: ``<CORE_STEREO>_route_<YYYY-MM-DD_HHMMSS>.cdxml``), or
                 null when nothing was drawn (no step) or it could not be
                 written (``warnings`` says why).
``opened``       true when Windows was asked to open the file;
                 ``open_message`` says why not otherwise (or null).
``steps``        the number of reaction arrows drawn.
``experiments``  ELN numbers of the runs drawn, in drawing order.
``missing``      experiments of the route whose reaction is not stored yet:
                 ``[{"experiment_ref", "experiment_code", "experiment_url",
                 "compound"}]`` (``compound`` = the ``CORE_STEREO`` made
                 there). Opening each once in the ELN stores it.
``notes``        plain-language remarks (runs left out and why, links that
                 did not match, a route cut because it loops).
``choices``      one entry per run drawn, in drawing order, for switching
                 the starting material: ``{"experiment_ref",
                 "experiment_code", "compound", "row", "by", "auto_row",
                 "ambiguous", "candidates"}``. ``row`` = the reactant row used
                 as SM (null: none); ``by`` = ``"user"``, ``"auto"`` or null;
                 ``auto_row`` = what the automatic choice gives (null: none);
                 ``ambiguous`` = true when two or more reactants have 1
                 equivalent; ``candidates`` = every reactant of the run:
                 ``[{"row", "name", "eq", "mass"}]`` (``name`` as stored,
                 else its formula, else null; ``eq`` a number or null;
                 ``mass`` the formatted mass as on a run line, e.g. "1.90 g",
                 or null).
``cdxml``        the document text when it is at most
                 :data:`MAX_ROUTE_CDXML_CHARS` characters (for "Save a copy"),
                 else null.

Compound folders and spectra
----------------------------
Every stereo variant gets a folder on the registry's PC:
``<files folder>/<CORE_STEREO>`` (``files.folder`` in ``config.toml``,
default ``compounds`` inside the registry home). ``register`` makes it when an
ID is created (also for an ID that already existed) and puts the structure in
it as ``<CORE_STEREO>.mol``. The registry never changes, moves or removes
anything in a folder afterwards, and never overwrites a file. Not being able
to make the folder is never an error: the ID is issued all the same and
``warnings`` says what went wrong. Other programs (the MestReNova add-on) put
spectra into the folder; what they measured is recorded per batch in the
registry (``RegistryService.record_spectra``).

``compound_files`` answers ``{"core_stereo_id", "folder", "spectra", "files",
"files_truncated", "warnings"}``:

``folder``   ``{"path", "exists"}``, or null when folders cannot be used for
             this ID (its text is not usable as a folder name).
``spectra``  the spectra recorded for the batches of this stereo variant, by
             ID and spectrum key. Each is ``{"full_id", "spectrum_key",
             "updated_at", "experiment_code", "title", "comment", "sample",
             "nucleus", "solvent", "experiment", "pulse_sequence",
             "frequency_mhz", "dimensions", "report", "parameters",
             "mnova_file", "pdf_file", "pdf_available", "crude",
             "side_product"}``. ``crude`` is true for a spectrum saved with
             the add-on's "Crude" box and ``side_product`` for one saved with
             its "Undesired side product" box: of
             such a spectrum only ``mnova_file`` is sent (every other detail
             is null or empty, ``pdf_available`` false) and the page shows
             just that path. Text fields are
             text or null; ``frequency_mhz`` a number or null; ``dimensions``
             a whole number or null; ``report`` the multiplet report as ONE
             LINE OF PLAIN TEXT or null (the HTML report is never sent);
             ``parameters`` a list of ``{"name", "value"}`` (acquisition
             parameters, texts); ``mnova_file`` / ``pdf_file`` the recorded
             paths as text; ``pdf_available`` true when ``pdf_file`` can be
             read with ``read_pdf`` right now.
``files``    the regular files lying directly in the folder (no subfolders),
             by name, at most :data:`MAX_FOLDER_FILES` (``files_truncated``
             says whether more exist): ``{"name", "size", "modified",
             "is_pdf", "recorded"}``; ``modified`` is ISO 8601 UTC;
             ``recorded`` is true when the file is the ``mnova_file`` or
             ``pdf_file`` of one of ``spectra``.

``read_pdf`` only ever serves a PDF: a regular file whose name ends in
``.pdf``, that starts with ``%PDF-`` and is at most :data:`MAX_PDF_BYTES`
long. With ``name`` the file must lie directly in the compound's folder
(``name`` is a plain file name, never a path); with ``full_id`` and
``spectrum_key`` it is the ``pdf_file`` recorded for that spectrum. The page
never sends a path. A file is read piece by piece (Firefox limits a message
to 1 MB): ask again with ``offset`` advanced by the bytes received until
``eof`` is true; if ``size`` differs from the first answer the file changed
meanwhile and the read must start again.

Compound search
---------------
A CORE is listed when it matches the ``text`` (if given) AND the query
structure (if given); without either, every CORE is listed.

``text`` matches a CORE when ANY of these holds (``matched_by`` names which):

``id``         the text is an ID of this registry (full ID, ``CORE_STEREO``,
               ``CORE`` or its plain number) naming this CORE;
``inchikey``   the text is an InChIKey (or the first block of one) equal to
               the InChIKey of one of its stereo variants or of the CORE;
``structure``  the text starts with ``InChI=`` and is a readable InChI, or is
               a readable SMILES, and that structure has the same
               constitution as the CORE (same core key; stereo is ignored);
``name``       the text occurs (ignoring case) in a stored name of one of its
               stereo variants;
``formula``    the text equals the CORE's formula or its sum formula;
``experiment`` the text occurs (ignoring case) in the ELN number of an
               experiment in which the CORE was made, or equals that
               experiment's internal key.

The query structure matches a CORE (``matched_by`` then contains ``drawn``):

``substructure``  when the stored structure of one of its stereo variants
                  contains the query as a substructure (stereo, and explicit
                  hydrogens of the query, are ignored);
``exact``         when the query has the same constitution as the CORE.

A text or query structure that cannot be used as asked is never an error by
itself: the result's ``notes`` say in plain words how the search was read
(for example "Read as SMILES" or "The drawn structure could not be read").
An unreadable or empty query structure matches nothing.

Capture reaction
----------------
The four operations of :data:`CAPTURE_OPS` read a drawn reaction scheme from
a picture (a screenshot the user cut out in the extension's capture page) and
hand the result to ChemDraw. Everything runs on this PC; nothing is sent
anywhere. They need NO registry: the host serves them without opening one and
never answers them with ``registry_missing``. The extension sends them only
from its capture page.

Recognition is an optional part, installed with ``compound-registry
install-recognition`` into its own folder and Python environment. A worker
process of the host loads the models once and stays alive. The result is a
DRAFT the user must check: wrong answers often look valid.

``recognition_status`` answers:

``installed``     true when the recognition environment and the model files
                  are in place.
``state``         one of :data:`RECOGNITION_STATES`: ``not_installed``;
                  ``stopped`` (installed, no worker running); ``loading``
                  (worker started, models loading); ``ready``; ``failed``
                  (the worker could not be started or died while loading).
``detail``        optional plain text for the user: how to install it, or
                  why it failed. Never contains anything read from a picture.
``load_seconds``  optional number: how long loading took (``ready``) or has
                  taken so far (``loading``).

``recognize`` answers, for the picture as received:

``width``, ``height``  its size in pixels (whole numbers).
``molecules``     every molecule found, also those in no reaction:
                  ``{"n", "box", "smiles", "molfile", "confidence",
                  "warnings"}``. ``n`` numbers them 1, 2, 3, ... in list
                  order. ``box`` is ``[x0, y0, x1, y1]`` in pixels of the
                  picture (whole numbers, ``0 <= x0 < x1 <= width``,
                  ``0 <= y0 < y1 <= height``). ``smiles`` is the canonical
                  SMILES from the registry's RDKit, or null when the
                  structure could not be read; a placeholder (R group) stays
                  in it as ``*``. ``molfile`` is a V2000 molfile with 2D
                  coordinates, or null: the structure of ``smiles`` (stereo
                  included: wedges, and the chiral flag when there is one),
                  with its atoms where the picture has them whenever the
                  drawing could be used. ``confidence`` is the model's own
                  value from 0 to 1, or null. ``warnings`` is a list of
                  :data:`MOLECULE_WARNING_CODES`.
``reactions``     the steps found, in reading order:
                  ``{"reactants", "agents", "products", "conditions",
                  "reaction_smiles"}``. The first three are lists of molecule
                  numbers ``n``; ``agents`` are the molecules drawn over or
                  under the arrow. A molecule may be in several steps (the
                  product of one and the reactant of the next).
                  ``conditions`` are the text blocks at the arrow:
                  ``{"box", "lines"}`` (``lines`` = the text read, one item
                  per line). ``reaction_smiles`` is
                  ``reactants>agents>products`` from the molecules' SMILES
                  (each part joined with "."; agents that could not be read
                  are left out), or null when a reactant or product has no
                  SMILES or the step has neither reactants nor products.
                  Mode ``molecule`` always gives ``[]``.
``unassigned``    the numbers of the molecules that are in no reaction.
``seconds``       how long the recognition took (number).
``warnings``      a list of :data:`RECOGNITION_WARNING_CODES`.

At most :data:`MAX_RECOGNITION_MOLECULES` molecules are returned (the first
ones found; the result's ``warnings`` then contain ``truncated``).

Molecule warning codes (:data:`MOLECULE_WARNING_CODES`), computed by the host
with the registry's RDKit:

``unparsable``            the structure could not be read (``smiles`` null).
``placeholder``           contains a dummy atom / R group.
``isotope``               contains an isotope label (often a misread).
``unusual_element``       contains an element that is rare in organic
                          synthesis (often a misread).
``stereo``                has a stereocentre (with or without a wedge) or a
                          double bond that is or could be E/Z: the user
                          should check the wedges and the geometry.
``charged_or_salt``       has charges or several fragments: the user should
                          check the counter-ion.
``low_confidence``        the model's confidence is low. ``recognize`` only.
``duplicate``             the same structure (the same ``smiles``) appears
                          more than once in the picture. ``recognize`` only.
``smiles_molfile_differ`` the model's two answers (SMILES and molfile)
                          describe different structures. A molfile that only
                          leaves a group as a placeholder which the SMILES
                          has expanded (an abbreviation) does not count.
                          ``recognize`` only.

``describe_structures`` reports only the first six (what can be told from one
structure alone).

Result warning codes (:data:`RECOGNITION_WARNING_CODES`):

``no_molecules``          no molecule was found in the picture.
``no_reaction``           mode ``reaction``: molecules were found but no
                          reaction.
``unassigned_molecules``  mode ``reaction``: at least one reaction was found,
                          and some molecules are in none (a step may have
                          been missed).
``truncated``             more than :data:`MAX_RECOGNITION_MOLECULES`
                          molecules were found; the rest was left out.

Errors of ``recognize``:

``recognition_not_installed``  the optional part is not installed; the
                               message names the command that installs it.
``recognition_failed``         the worker could not be started, died, gave no
                               answer in time or reported a model error. The
                               message is plain text without anything read
                               from the picture.
``image_invalid``              ``image`` is not base64 of a PNG, or the
                               picture is smaller than
                               :data:`MIN_IMAGE_SIDE` or larger than
                               :data:`MAX_IMAGE_SIDE` pixels on a side.

A wrong type, a missing key or an ``image`` longer than
:data:`MAX_IMAGE_BASE64_CHARS` is ``bad_request`` like everywhere else.

``reaction_to_chemdraw`` draws ``steps`` as consecutive reaction steps. A
step is an object with exactly these keys::

    {"reactants":  [molfile, ...],   # required, 0..MAX_CHEMDRAW_STEP_MOLECULES
     "products":   [molfile, ...],   # required, 0..MAX_CHEMDRAW_STEP_MOLECULES
     "agents":     [molfile, ...],   # optional (default []): drawn over the arrow
     "conditions": [text, ...]}      # optional (default []): lines written at the arrow

A step needs at least one reactant or product. Instead of ``steps`` the
request may give ``molecules``: a list of 1 to :data:`MAX_CHEMDRAW_MOLECULES`
molfiles, drawn side by side as separate structures, with no arrow and no
reaction (the capture of "A single molecule", or molecules the user gave no
role). Exactly one of ``steps`` and ``molecules`` is given. A molfile is
non-blank text of at most :data:`MAX_STRUCTURE_CHARS` characters. A condition line is one line
of at most :data:`MAX_REACTION_TEXT` characters without control characters;
it is trimmed and blank lines are dropped; at most
:data:`MAX_CHEMDRAW_CONDITION_LINES` lines per step. The result's ``path`` is
the file written, ``opened`` is true when the PC was asked to open it, and
``message`` (optional) says in plain words why it was not opened.

Supporting information (SI)
---------------------------
The registry writes the experimental part of a paper's Supporting Information
from the batches ticked "for_publi" (see "Publication data"): one entry per
stereo variant whose selected batch is not retired, in Word (``si.docx``) and
LaTeX (``si.tex``). Everything comes from the registry; what the user corrects
(labels, procedure text, NMR choice) is stored in the registry too, so a new
export reproduces it. Model, rules and line formats in detail:
``si_model.py`` (CONTRACT) and ``si.py``.

Order. Simplest first: by ``depth`` (the number of steps on the longest path
from purchased material to the compound, from ``routes.build_route``; 0 when
no step is known), then by the ``created`` date of the selected batch's
experiment (``details.created``; unknown last), then by CORE_STEREO in natural
order. A compound that is a reactant of another entry's experiment therefore
always comes before it.

Labels. Automatic: :data:`SI_LABEL_PREFIX` + position ("S1", "S2", ...), with
:data:`SI_RAC_SUFFIX` ("-rac") when the stereo variant's mode is ``rac``. A
label the user typed (``set_si_entry``) replaces it for that compound and is
kept on every later export. Two entries with the same label get a warning
(the export still runs). Labels are used in the headings, under the drawn
compounds of every scheme, and in a procedure text for compound IDs
(CORE_STEREO or full batch ID) and for the ELN code of an entry's experiment
(when that experiment holds exactly one SI entry).

Each entry (exact formats in ``si_model.py``):

* heading: "<name> (<label>)" or "<label>" alone when no name is stored;
* scheme: the selected batch's experiment as ONE reaction step drawn by
  ``cdxml.render_route``: its reactants drawn (labelled when they are SI
  entries), reagents written above the arrow ("K2CO3 (2 eq)"), solvents,
  temperature and duration below it ("MeCN", "rt", "16 h"), the product
  drawn and labelled. No scheme (missing ``reaction``) when no reaction is
  stored for that experiment;
* procedure: the stored custom text, else the ELN ``procedure`` field of that
  experiment VERBATIM (paragraphs kept); missing ``procedure`` when neither;
* data lines, in this order, each left out when it has nothing to say:
  Yield, Rf, Aspect, Mp, optical rotation, one line per chosen NMR spectrum
  (1H, 13C, 19F, 31P, then other nuclei), IR, HRMS.

NMR choice. Default: the latest 1D 13C spectrum of the selected batch that has
a report (not crude, not in purification, not a side product), and with it
every other such 1D spectrum of the SAME MestReNova document (``mnova_file``,
which normally holds the 1H). Without a 13C, the latest such 1H and its
document. The user may tick other spectra of any batch of the same stereo
variant (``set_si_entry`` ``spectra``); the list then replaces the default
(``spectra_custom``) until it is set back to null. A chosen spectrum that no
longer exists is skipped with a warning.

Missing. An entry lists what is missing (``missing``: ``{"key", "label"}``):
first the keys of :data:`SI_MISSING_LABELS` that apply, then the publication
data's own ``missing`` (keys of :data:`PUBLICATION_MISSING_LABELS`). The
export never stops for missing data; it writes what is known.

Operations (``si_overview`` and ``si_entry`` change nothing)::

    si_overview {}                       -> SiOverview
    si_entry {"core_stereo_id"}          -> {"entry": SiEntry | null, "warnings": [text]}
    set_si_entry {"core_stereo_id",      # at least one of the three keys below;
                  "label"?: text|null,   #   a key that is left out is kept, null resets
                  "procedure"?: long text|null,
                  "spectra"?: [{"full_id", "spectrum_key"}, ...]|null}
                                         -> {"entry": SiEntry | null, "changed": bool}
    export_si {"format": one of SI_FORMATS, "open"?: bool (default false)}
                                         -> SiExport

    SiOverview = {"entries": [SiEntry, ...],     # in SI order
                  "folder": text,                # the SI folder (where export_si writes)
                  "warnings": [text, ...]}

    SiEntry = {"core_stereo_id", "id",           # id: the selected batch's full ID
               "experiment_ref", "experiment_code", "experiment_url",
               "name": text|null, "position": int (1..), "depth": int (0..),
               "label": text, "auto_label": text, "label_custom": bool,
               "procedure": long text|null,      # what the SI uses
               "procedure_source": one of SI_PROCEDURE_SOURCES | null,
               "eln_procedure": long text|null,  # the ELN field, for comparing / resetting
               "spectra": [SpectrumChoice, ...], # every 1D spectrum with a report of the
                                                 # variant's active batches, newest first
               "spectra_custom": bool,
               "lines": [{"key": one of SI_LINE_KEYS, "text": plain text}, ...],
               "scheme": bool,                   # a reaction is stored, so a scheme is drawn
               "missing": [{"key", "label"}, ...],
               "warnings": [text, ...]}

    SpectrumChoice = {"full_id", "spectrum_key", "nucleus": text|null, "title": text|null,
                      "mnova_file": text|null, "updated_at": text,
                      "selected": bool,          # used in the SI now
                      "default": bool}           # would be used by the default rule

    SiExport = {"folder": text,
                "files": [{"kind": one of SI_FILE_KINDS, "path": text}, ...],
                "entries": int, "incomplete": int,     # entries with something missing
                "schemes": {"written": int,      # new or regenerated .cdxml files
                            "kept": int,         # .cdxml files the user edited, kept as they are
                            "rendered": int},    # .pdf made from a .cdxml (LaTeX)
                "office": {"chemdraw": bool, "word": bool},   # whether each could be used
                "opened": bool, "warnings": [text, ...]}

``set_si_entry``: ``label`` is one line of at most :data:`MAX_SI_LABEL`
characters, ``procedure`` at most :data:`MAX_REACTION_LONG_TEXT` characters
(line breaks allowed), ``spectra`` at most :data:`MAX_SI_SPECTRA` items, each
an existing 1D spectrum with a report of an active batch of that stereo
variant (``invalid_argument`` otherwise); duplicates are dropped. Blank text
counts as null. ``NotFoundError`` for an unknown stereo variant. Settings may
be stored for a variant that is not (or no longer) in the SI; they apply when
it is. Stored per stereo variant in the annotation table ``si_entries``
(canonical JSON ``{"label", "procedure", "spectra"}``), every change in the
event log (``si_entry_set``). ``entry`` is null when the variant is not in the
SI. ``changed`` is false when the stored settings were already the same.

The SI folder is ``<registry home>/SI``. ``export_si`` writes into it:

* ``schemes/<CORE_STEREO>.cdxml``, one per entry with a scheme, named by the
  stable ID (not by the label). ``schemes/manifest.json`` records the SHA-256
  of every .cdxml the export wrote. A .cdxml whose content no longer matches
  its record was edited by the user in ChemDraw: it is KEPT as it is (counted
  in ``kept``); otherwise it is rewritten from the registry. Deleting a file
  makes the next export write it again.
* ``latex``: ``si.tex`` (a complete document) and ``labels.tex`` (one macro
  per label, so ``\\cmpd{<CORE_STEREO>}`` writes the label; si.tex uses it in
  every heading and procedure), and ``schemes/<CORE_STEREO>.pdf`` made from
  the .cdxml by the local ChemDraw (EPS) and MiKTeX/TeX Live ``epstopdf``
  whenever the .pdf is missing or older than the .cdxml. So: edit a .cdxml in
  ChemDraw, export again (or ``compound-registry si export``), and the PDF
  follows.
* ``docx``: ``si.docx``. Each scheme is inserted by the local Word as an
  embedded ChemDraw object (double-click opens it in ChemDraw). When Word or
  ChemDraw cannot be used the scheme is written as a line naming its .cdxml
  file, with a warning. If ``si.docx`` is open in Word (cannot be replaced),
  the document is written as ``si_<local time>.docx`` with a warning.

ChemDraw and Word are started hidden as NEW processes and quit again; windows
the user has open are never touched. Problems with them, the folder or a file
are reported in ``warnings``, never raised. ``open`` asks the system to open
the folder. The extension waits :data:`EXPORT_SI_TIMEOUT_S` (+60 s) for it.

Raw NMR data (Bruker)
---------------------
The registry keeps an index of the Bruker datasets in some NMR folders (the
group spectrometers' folders and the user's own) and shows, in the NMR tab of
the catalogue, which dataset belongs to which ELN experiment: "chem.048" is
measured for "ABC-017" because a title the user typed on the spectrometer
reads "Nummer ABC-017-FC2-A1-8". Implementation: ``nmr_index.py``.

Layout read. A folder of the settings holds dataset folders (``chem.048``,
``group500_.4000``, any name); a dataset holds experiment folders (all
digits: ``1``, ``2``, ...) that contain ``acqus``; an experiment holds
processing folders ``pdata/<digits>/`` with a ``title`` file. Read per
experiment: every ``pdata/*/title`` (the text the user typed) and from
``acqus`` the parameters ``USERA1``..``USERA5`` (free text, usually empty),
``NUC1``, ``PULPROG``, ``EXP``, ``SOLVENT`` and ``DATE`` (seconds since 1970,
shown as local time); the experiment is 2D when ``acqu2s`` exists. Nothing
else is read (never ``fid``, ``ser``, ``1r``...).

Code rule. The ELN code is the user's acronym (:data:`NMR_ACRONYM_PATTERN`,
stored upper case), a HYPHEN, then digits: ``ABC-017``, ``abc-17``,
``ABC-0017`` all give ``ABC-017`` (the number written with at least
:data:`NMR_CODE_DIGITS` digits). Without the hyphen ("ABC017", "ABC 017") it
is not a code. The acronym must not follow a letter or digit ("XABC-1" is no
code) and the digits end at the first non-digit ("ABC-017-FC2-A1-8" ->
ABC-017). Case is ignored. Texts are searched in this order: experiments by
number, in each its titles by processing number, then USERA1..5; one dataset
gives each distinct code once, in the order found. Datasets without a code
are never shown.

Read once. A dataset folder that has been read is recorded in the index file
``<registry home>/`` :data:`NMR_INDEX_FILENAME` (SQLite) with every text and
parameter above, and when it was read. A scan lists each folder (cheap; the
listing gives each dataset folder's modified time) and reads, newest
(modified time) first, the names it has not recorded and the recorded ones
that are still YOUNG: read before :data:`NMR_EMPTY_GRACE_H` hours had passed
since the folder's current modified time (a measurement may still add
experiments: 1H first, 13C later). A re-read replaces the dataset's records;
if it fails, the old records stay. A dataset read at least
:data:`NMR_EMPTY_GRACE_H` hours after its folder was last modified is final
and NEVER read again (datasets are not changed after measurement), unless its
folder's modified time changes (an experiment folder was added). Because the raw texts are kept,
changing the acronym needs no new reading. Not recorded, so tried again at the
next scan: a dataset that could not be read (network error), and a folder
without any experiment that has ``acqus`` when it is younger than
:data:`NMR_EMPTY_GRACE_H` hours (a measurement just starting). The index
survives restarts; deleting the file only means the next scan reads
everything again.

Scan. ``nmr_index`` with ``"scan": true`` starts a scan unless one is running
or nothing is set (no acronym or no folder). The scan runs in its own Python
process (``python -m compound_registry.nmr_index scan --home <home>``),
started outside the browser's job object like ``open_outside_job`` (so it is
not killed when the browser closes the host), without a window and without
the host's stdin/stdout. Only one scan runs at a time: it claims the index
file; a claim whose heartbeat is older than :data:`NMR_SCAN_STALE_S` seconds
counts as dead. Progress is committed at least every
:data:`NMR_COMMIT_EVERY` datasets, so a killed scan loses little and the next
one continues. An unreachable folder (drive not mounted) is reported for that
folder and the others are scanned. The page asks ``nmr_index`` with
``"scan": true`` once each time it opens, then ``nmr_index`` without scan
every :data:`NMR_POLL_MS` ms while a scan runs. The CLI does the same in the
foreground: ``compound-registry nmr scan`` / ``nmr list`` / ``nmr set``.

Settings (stored in the index file, not in config.toml): ``acronym`` (null
until set; ``suggested_acronym`` is the most frequent letter prefix of the
registry's experiment codes, for the page to pre-fill) and ``folders``
(absolute paths, at most :data:`MAX_NMR_FOLDERS`, each at most
:data:`MAX_NMR_FOLDER_TEXT` characters, duplicates (case-insensitive, after
normalising) dropped, order kept; empty by default). A folder removed from
the settings is hidden, its records are kept.

Operations::

    nmr_index {"scan"?: bool (default false)}            -> NmrIndex
    set_nmr_settings {"acronym"?: text|null,             # at least one key;
                      "folders"?: [text, ...]}           #   a key left out is kept
                                                         -> NmrIndex

    NmrIndex = {"settings": {"acronym": text|null, "suggested_acronym": text|null,
                             "folders": [text, ...]},
                "scan": NmrScan,
                "rows": [NmrRow, ...],      # by code number, then acquired, then dataset
                "warnings": [text, ...]}

    NmrScan = {"state": one of NMR_SCAN_STATES,
               "started_now": bool,          # this request started it
               "started_at": text|null,      # ISO local time of the running / last scan
               "finished_at": text|null,     # end of the last scan that finished
               "folders": [{"path": text,    # as in the settings, same order
                            "reachable": bool|null,     # at the last listing; null: never listed
                            "datasets": int,            # recorded (read) dataset folders
                            "pending": int|null,        # left to read in the running scan
                            "checked_at": text|null,    # last complete listing + reading
                            "error": text|null}, ...],
               "error": text|null}           # why the last scan stopped early

    NmrRow = {"code": text,                  # "ABC-017"
              "folder": text,                # the settings folder it lies in
              "dataset": text,               # "chem.048"
              "path": text,                  # full path of the dataset folder
              "acquired": text|null,         # earliest DATE of its experiments, ISO local
              "title": text,                 # the LINE of text the code was found in (<= MAX_NMR_TITLE)
              "experiments": [{"expno": int, "nucleus": text|null, "dimensions": 1|2,
                               "pulse_program": text|null, "experiment": text|null,
                               "solvent": text|null, "acquired": text|null,
                               "title": text|null}, ...],      # by expno
              "batches": [{"full_id": text, "core_stereo_id": text,
                           "name": text|null}, ...]}  # active batches whose ELN
                                                      # experiment code is this code
                                                      # (case ignored), by full ID

``set_nmr_settings``: ``acronym`` must match :data:`NMR_ACRONYM_PATTERN`
(null or blank: unset); ``folders`` items must be absolute paths
(``C:\\...``, ``N:\\...``, ``\\\\server\\share\\...``) without control
characters (``invalid_argument`` otherwise). ``rows`` hold at most
:data:`MAX_NMR_ROWS` rows (a warning says when more exist).

Which registry
--------------
The host NEVER creates a registry: a new, empty one would issue IDs that
already exist in the user's notebooks. If the configured home folder, its
``config.toml`` or the database is missing, every request is answered with
``registry_missing``. Registries are created only by an explicit installer
step. The host decides its registry once at start-up; if the configuration
says something else at a later request, it answers that request with
``registry_changed`` and exits, so the next connection starts from the new
configuration and the panel can show the registry actually in use.

Why ``confirm``: an issued ID is permanent, and the user confirms a drawing
and a stereo mode in the panel. If what the host computes at registration time
is not what the user saw (the text changed, the configured default mode
changed, the chemistry software changed), no ID is issued.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from .errors import RegistryError

__all__ = [
    "PROTOCOL_VERSION", "HOST_NAME", "EXTENSION_ID", "CHROME_EXTENSION_ID", "CHROME_ORIGIN", "MAX_REQUEST_BYTES", "MAX_RESPONSE_BYTES",
    "MAX_STRUCTURE_CHARS", "OPS", "HOST_ERROR_CODES", "HOME_SOURCES", "PING_RESULT_KEYS",
    "MATCH_MODES", "ORDERS", "MATCH_REASONS", "MAX_SEARCH_TEXT", "MAX_NAME_TEXT",
    "NAME_SOURCES", "NAME_GENERATION_TIMEOUT_S",
    "DEFAULT_PAGE_SIZE", "MAX_PAGE_SIZE", "MAX_OFFSET", "MAX_ITEM_EXPERIMENTS",
    "MAX_YIELD_PERCENT", "DEFAULT_YIELD_PAGE_SIZE", "MAX_YIELD_PAGE_SIZE", "YIELD_KINDS",
    "PDF_CHUNK_BYTES", "MAX_PDF_BYTES", "MAX_FOLDER_FILES", "MAX_FILE_NAME", "MAX_SPECTRUM_KEY",
    "MAX_REACTION_ROWS", "MAX_REACTION_TEXT", "MAX_REACTION_NUMBER", "AMOUNTS_SHOWN",
    "REACTION_KEYS", "COMPONENT_KEYS", "AMOUNT_KEYS", "SOLVENT_KEYS", "MAX_ROUTE_CDXML_CHARS",
    "MAX_REACTION_LONG_TEXT", "REACTION_OPTIONAL_KEYS", "COMPONENT_OPTIONAL_KEYS",
    "PRODUCT_KEYS", "DETAILS_KEYS", "DETAILS_LONG_TEXTS", "SAFETY_KEYS", "SAFETY_FLAGS",
    "SAFETY_LONG_TEXTS", "DERIVED_SMILES_KEY", "DERIVED_REACTION_SMILES_KEY",
    "LIMITING_BY",
    "HRMS_METHODS", "HRMS_IONS", "HRMS_ION_KEYS", "ION_ELEMENT_MASSES", "ELECTRON_MASS",
    "APPEARANCE_STATES", "MP_REQUIRED_STATES", "APPEARANCE_COLORS", "PUBLICATION_GROUPS",
    "PUBLICATION_DATA_KEYS", "GROUP_STATUSES", "PUBLICATION_MISSING_LABELS", "OPTICAL_STATUSES",
    "OPTICAL_LABELS", "MAX_ELUENT_SOLVENTS", "MAX_PUBLICATION_TEXT", "MAX_IR_TEXT", "MAX_MZ",
    "MAX_ROTATION", "MAX_PUBLICATION_PAGE_SIZE",
    "SI_FORMATS", "SI_FILE_KINDS", "SI_LINE_KEYS", "SI_PROCEDURE_SOURCES", "SI_MISSING_LABELS",
    "SI_LABEL_PREFIX", "SI_RAC_SUFFIX", "SI_FOLDER_NAME", "MAX_SI_LABEL", "MAX_SI_SPECTRA",
    "EXPORT_SI_TIMEOUT_S", "IR_METHOD_TEXT",
    "NMR_INDEX_FILENAME", "NMR_ACRONYM_PATTERN", "NMR_CODE_DIGITS", "NMR_EMPTY_GRACE_H",
    "NMR_SCAN_STALE_S", "NMR_COMMIT_EVERY", "NMR_POLL_MS", "NMR_SCAN_STATES", "MAX_NMR_FOLDERS",
    "MAX_NMR_FOLDER_TEXT", "MAX_NMR_TITLE", "MAX_NMR_ROWS",
    "CAPTURE_OPS", "MAX_IMAGE_BASE64_CHARS", "MIN_IMAGE_SIDE", "MAX_IMAGE_SIDE",
    "RECOGNITION_MODES", "RECOGNITION_STATES", "RECOGNIZE_TIMEOUT_S",
    "MAX_RECOGNITION_MOLECULES", "MOLECULE_WARNING_CODES", "STRUCTURE_WARNING_CODES",
    "RECOGNITION_WARNING_CODES", "MAX_DESCRIBE_STRUCTURES", "MAX_CHEMDRAW_STEPS", "MAX_CHEMDRAW_MOLECULES",
    "MAX_CHEMDRAW_STEP_MOLECULES", "MAX_CHEMDRAW_CONDITION_LINES", "CHEMDRAW_STEP_KEYS",
    "CONFIRM_KEYS", "SOURCE", "ProtocolError", "Request", "parse_request", "ok_response", "error_response",
    "is_safe_url",
]

PROTOCOL_VERSION = 1

#: Name of the native messaging host (manifest ``name``, registry key, and the
#: argument of ``browser.runtime.connectNative``).
HOST_NAME = "compound_registry"

#: Add-on ID of the extension (``browser_specific_settings.gecko.id``). It is
#: the only entry of the host manifest's ``allowed_extensions``, and the host
#: also checks it against the caller ID Firefox passes on the command line.
EXTENSION_ID = "compound-registry@registry.local"

#: The Chrome build of the same extension (folder ``chrome-extension/``,
#: loaded unpacked). Chrome derives its ID from the public key in the
#: manifest (``extension/static/chrome-key.json``). Chrome starts the host with
#: this origin as first argument (and ``--parent-window=...`` on Windows); it is
#: the only entry of the Chrome host manifest's ``allowed_origins`` and the
#: host refuses (``forbidden_caller``) any other ``chrome-extension://``
#: caller. Both browsers use the SAME registry (one shared host configuration),
#: so an ID means the same compound whichever browser issued it.
CHROME_EXTENSION_ID = "imkbdobpgmdgbpfeencchphiegjledoj"
CHROME_ORIGIN = f"chrome-extension://{CHROME_EXTENSION_ID}/"

#: ``source`` stored with batches registered through the host.
SOURCE = "extension"

MAX_REQUEST_BYTES = 1024 * 1024      # larger frames are refused (frame_too_large)
MAX_RESPONSE_BYTES = 900_000         # Firefox's limit is 1 MB; keep a margin
MAX_STRUCTURE_CHARS = 500_000        # a molfile or SMILES

MAX_ID_TEXT = 64
MAX_REF_TEXT = 200                   # experiment_ref, experiment_code, a full ID
MAX_URL_TEXT = 2000
MAX_REASON_TEXT = 2000
MAX_PRODUCT_INDEX = 999
MAX_IGNORED_ITEMS = 50
MAX_IGNORED_ITEM_TEXT = 1000

OPS = ("ping", "analyze", "register", "retire", "find", "compounds", "set_name",
       "generate_name", "set_yield", "yields", "compound_files", "read_pdf",
       "set_reaction", "route", "set_limiting", "publication", "set_publication", "publications",
       "si_overview", "si_entry", "set_si_entry", "export_si",
       "nmr_index", "set_nmr_settings",
       "recognition_status", "recognize", "describe_structures", "reaction_to_chemdraw")

#: The operations of "Capture reaction". The host serves them WITHOUT a
#: registry (never ``registry_missing``); the extension sends them only from
#: its capture page.
CAPTURE_OPS = ("recognition_status", "recognize", "describe_structures", "reaction_to_chemdraw")

#: ``recognize``: ``image`` is base64 of a PNG of at most this many characters
#: (675 000 bytes), so that the whole request stays under MAX_REQUEST_BYTES.
MAX_IMAGE_BASE64_CHARS = 900_000
#: ``recognize``: a picture must be at least / at most this many pixels wide
#: and high (``image_invalid`` otherwise).
MIN_IMAGE_SIDE = 16
MAX_IMAGE_SIDE = 8000
#: ``mode`` of ``recognize``: a reaction scheme, or a picture of one molecule.
RECOGNITION_MODES = ("reaction", "molecule")
#: ``state`` of ``recognition_status``.
RECOGNITION_STATES = ("not_installed", "stopped", "loading", "ready", "failed")
#: The host answers ``recognize`` within this many seconds (waiting for the
#: models to load included), with ``recognition_failed`` when the worker was
#: not done by then; the extension must wait longer than this.
RECOGNIZE_TIMEOUT_S = 270
#: ``recognize`` returns at most this many molecules.
MAX_RECOGNITION_MOLECULES = 60
#: ``warnings`` of a molecule (see "Capture reaction").
MOLECULE_WARNING_CODES = ("unparsable", "placeholder", "isotope", "unusual_element", "stereo",
                          "charged_or_salt", "low_confidence", "duplicate",
                          "smiles_molfile_differ")
#: The molecule warnings ``describe_structures`` can report: those that can
#: be told from one structure alone.
STRUCTURE_WARNING_CODES = ("unparsable", "placeholder", "isotope", "unusual_element", "stereo",
                           "charged_or_salt")
#: ``warnings`` of a ``recognize`` result.
RECOGNITION_WARNING_CODES = ("no_molecules", "no_reaction", "unassigned_molecules", "truncated")

#: ``describe_structures``: at most this many structures per request.
MAX_DESCRIBE_STRUCTURES = 50

#: ``reaction_to_chemdraw``: limits of ``steps`` (see "Capture reaction").
MAX_CHEMDRAW_STEPS = 12
MAX_CHEMDRAW_STEP_MOLECULES = 10     # per list: reactants, agents, products
MAX_CHEMDRAW_CONDITION_LINES = 20    # per step
#: ``reaction_to_chemdraw``: at most this many ``molecules`` drawn alone.
MAX_CHEMDRAW_MOLECULES = 60
CHEMDRAW_STEP_KEYS = ("reactants", "agents", "products", "conditions")

#: ``set_reaction``: limits of the ``reaction`` object (see "Reactions").
MAX_REACTION_ROWS = 50               # items per list (reactants, reagents, solvents)
MAX_REACTION_TEXT = 500              # any text in it
MAX_REACTION_NUMBER = 1e12           # any number in it
MAX_REACTION_LONG_TEXT = 50_000      # procedure, observation and the other long texts
AMOUNTS_SHOWN = ("actual", "planned")
REACTION_KEYS = ("reactants", "reagents", "products", "solvents", "temperature",
                 "reference_amount", "amounts_shown", "details")
#: Keys of ``reaction`` that may be left out (stored as [] / null).
REACTION_OPTIONAL_KEYS = ("products", "details")
COMPONENT_KEYS = ("row", "name", "formula", "cas", "source_experiment_ref",
                  "source_experiment_code", "molfile", "actual", "planned",
                  "eln_smiles", "mw", "concentration", "concentration_unit", "density",
                  "comment", "remaining_percent", "container", "container_code",
                  "chemical_ref", "hazard_codes", "h_statements", "p_statements")
#: Keys of a Component that may be left out (stored as null).
COMPONENT_OPTIONAL_KEYS = COMPONENT_KEYS[9:]
PRODUCT_KEYS = ("row", "name", "formula", "cas", "molfile", "eln_smiles", "mw", "eq",
                "n", "n_unit", "m", "m_unit", "grade", "yield_analytical", "yield_isolated",
                "comment", "lot_no", "hazard_codes", "h_statements", "p_statements")
AMOUNT_KEYS = ("eq", "n", "n_unit", "m", "m_unit", "v", "v_unit")
SOLVENT_KEYS = ("name", "volume", "unit")
DETAILS_KEYS = ("title", "carried_out_by", "created", "lab_journal", "project",
                "reaction_type", "reaction_status", "document_status", "duration",
                "pressure", "pressure_unit", "pressure_at_temperature",
                "pressure_at_temperature_unit", "gas", "product_retained", "procedure",
                "observation", "theoretical_background", "safety")
#: Details texts that are "long text" (line breaks allowed, MAX_REACTION_LONG_TEXT).
DETAILS_LONG_TEXTS = ("procedure", "observation", "theoretical_background")
SAFETY_KEYS = ("overnight", "reflux", "heating_stirring", "vacuum_pump", "cryostat",
               "gas_pressure", "gas_pressure_unit", "room", "hood", "electrical_other", "special_risks",
               "how_to_quench", "notes")
SAFETY_FLAGS = ("overnight", "reflux", "heating_stirring", "vacuum_pump", "cryostat")
SAFETY_LONG_TEXTS = ("special_risks", "how_to_quench", "notes")
#: Keys the host adds to what it stores (never accepted in a request).
DERIVED_SMILES_KEY = "smiles"
DERIVED_REACTION_SMILES_KEY = "reaction_smiles"

#: ``route``: the document text is returned only up to this size.
MAX_ROUTE_CDXML_CHARS = 700_000

#: ``route`` choices: who chose a run's starting material.
LIMITING_BY = ("user", "auto")

#: ``read_pdf`` sends at most this many bytes of the file per answer (as
#: base64 they stay well below MAX_RESPONSE_BYTES).
PDF_CHUNK_BYTES = 600_000
#: Larger PDFs are not served.
MAX_PDF_BYTES = 100 * 1024 * 1024
#: ``compound_files`` lists at most this many files of a folder.
MAX_FOLDER_FILES = 200
MAX_FILE_NAME = 255                  # ``name`` of ``read_pdf``
MAX_SPECTRUM_KEY = 300               # ``spectrum_key`` of ``read_pdf``

#: The two yields of a batch (keys of the stored yield and of ``set_yield``).
YIELD_KINDS = ("isolated", "analytical")
#: A yield is a number of percent from 0 to this (impure material can give
#: more than 100).
MAX_YIELD_PERCENT = 1000
DEFAULT_YIELD_PAGE_SIZE = 200        # ``limit`` of ``yields``
MAX_YIELD_PAGE_SIZE = 500

#: "for_publi" (see "Publication data").
HRMS_METHODS = ("ESI", "APCI", "EI")
#: key -> (label, charge, element delta of the ion relative to M). The label
#: uses plain characters; the extension may render the charge as superscript.
HRMS_IONS = {
    "M+H": ("[M+H]+", 1, {"H": 1}),
    "M+Na": ("[M+Na]+", 1, {"Na": 1}),
    "M+K": ("[M+K]+", 1, {"K": 1}),
    "M+NH4": ("[M+NH4]+", 1, {"N": 1, "H": 4}),
    "M+.": ("[M]+\u00b7", 1, {}),
    "M-H": ("[M\u2212H]\u2212", -1, {"H": -1}),
    "M+Cl": ("[M+Cl]\u2212", -1, {"Cl": 1}),
    "M+HCOO": ("[M+HCOO]\u2212", -1, {"C": 1, "H": 1, "O": 2}),
    "M+CH3COO": ("[M+CH3COO]\u2212", -1, {"C": 2, "H": 3, "O": 2}),
    "M-.": ("[M]\u2212\u00b7", -1, {}),
}
HRMS_ION_KEYS = tuple(HRMS_IONS)
#: Monoisotopic masses of the elements an ion adds or removes, and of the electron.
ION_ELEMENT_MASSES = {"H": 1.00782503223, "C": 12.0, "N": 14.00307400443, "O": 15.99491461957,
                      "Na": 22.9897692820, "K": 38.9637064864, "Cl": 34.968852682}
ELECTRON_MASS = 0.000548579909
APPEARANCE_STATES = ("crystalline solid", "solid", "powder", "amorphous solid", "foam", "wax",
                     "gum", "oil", "thick oil", "liquid")
#: States for which a melting point is required.
MP_REQUIRED_STATES = ("crystalline solid", "solid", "powder")
APPEARANCE_COLORS = ("colorless", "white", "off-white", "beige", "pale yellow", "yellow",
                     "orange", "red", "pink", "purple", "blue", "green", "brown", "grey", "black")
PUBLICATION_GROUPS = ("hrms", "rf", "ir", "rotation", "appearance", "melting_point")
PUBLICATION_DATA_KEYS = PUBLICATION_GROUPS
GROUP_STATUSES = ("ok", "missing", "not_required")
#: What can be missing, in the order ``missing`` lists it.
PUBLICATION_MISSING_LABELS = {
    "hrms.method": "HRMS method", "hrms.ion": "HRMS ion type", "hrms.found": "HRMS found m/z",
    "rf.value": "Rf value", "rf.eluent": "Rf eluent", "rf.ratio": "Rf eluent ratio",
    "ir": "IR peaks",
    "rotation.value": "Optical rotation value", "rotation.temperature": "Optical rotation temperature",
    "rotation.concentration": "Optical rotation concentration", "rotation.solvent": "Optical rotation solvent",
    "appearance.state": "Physical state", "appearance.color": "Color",
    "melting_point": "Melting point",
}
#: ``optical.status`` values (``chem.OPTICAL_STATUSES``) and their labels.
OPTICAL_STATUSES = ("chiral", "achiral", "racemic", "undefined", "mixture")
OPTICAL_LABELS = {"chiral": "chiral", "achiral": "compound achiral", "racemic": "racemic",
                  "undefined": "stereo undefined", "mixture": "stereoisomer mixture"}
MAX_ELUENT_SOLVENTS = 3
MAX_PUBLICATION_TEXT = 200
MAX_IR_TEXT = 2000
MAX_MZ = 100_000
MAX_ROTATION = 10_000
MAX_PUBLICATION_PAGE_SIZE = 1000

# ---------------------------------------------------------------- SI (see "Supporting information")
#: ``format`` of ``export_si``.
SI_FORMATS = ("docx", "latex", "both")
#: ``kind`` of a file an export wrote.
SI_FILE_KINDS = ("docx", "tex", "labels", "scheme", "pdf")
#: The data lines of an entry, in the order they are written.
SI_LINE_KEYS = ("yield", "rf", "aspect", "melting_point", "rotation", "nmr", "ir", "hrms")
#: Where an entry's procedure text comes from.
SI_PROCEDURE_SOURCES = ("custom", "eln")
#: What the SI itself can miss (before the publication data's own ``missing``).
SI_MISSING_LABELS = {
    "reaction": "Reaction (not stored)", "procedure": "Procedure", "yield": "Yield",
    "nmr.1H": "1H NMR", "nmr.13C": "13C NMR",
}
#: Automatic labels: prefix + position; racemic variants get the suffix.
SI_LABEL_PREFIX = "S"
SI_RAC_SUFFIX = "-rac"
#: The SI folder, inside the registry home folder.
SI_FOLDER_NAME = "SI"
MAX_SI_LABEL = 40
MAX_SI_SPECTRA = 20
#: ``export_si`` may take this long (ChemDraw and Word); the extension waits 60 s more.
EXPORT_SI_TIMEOUT_S = 600
#: Written in the IR line: "IR (ATR): ..." (the publication data has no IR method).
IR_METHOD_TEXT = "ATR"

# ---------------------------------------------------------------- raw NMR data (see "Raw NMR data")
#: The index of read Bruker datasets and the NMR settings, in the registry home folder.
NMR_INDEX_FILENAME = "nmr_index.sqlite"
#: An acronym: a letter, then letters or digits, 1 to 10 characters in all.
NMR_ACRONYM_PATTERN = r"^[A-Za-z][A-Za-z0-9]{0,9}$"
#: A code's number is written with at least this many digits (ABC-17 -> ABC-017).
NMR_CODE_DIGITS = 3
#: A folder without any experiment younger than this is tried again at the next scan.
NMR_EMPTY_GRACE_H = 24
#: A running scan whose heartbeat is older than this is taken as dead.
NMR_SCAN_STALE_S = 120
#: A scan commits what it read at least this often (datasets).
NMR_COMMIT_EVERY = 50
#: The page asks for progress this often while a scan runs.
NMR_POLL_MS = 3000
NMR_SCAN_STATES = ("idle", "running")
MAX_NMR_FOLDERS = 20
MAX_NMR_FOLDER_TEXT = 1000
MAX_NMR_TITLE = 500
MAX_NMR_ROWS = 5000

#: ``source`` of a stored name: typed by the user, or generated by the local
#: ChemDraw.
NAME_SOURCES = ("user", "chemdraw")
#: The host gives the naming program this long for one name (plus a few
#: seconds to stop it after a time-out); the extension must wait longer than
#: this for ``generate_name``.
NAME_GENERATION_TIMEOUT_S = 20

#: ``match`` of ``compounds``: how a drawn query structure is compared.
MATCH_MODES = ("substructure", "exact")
#: ``order`` of ``compounds``: by CORE number.
ORDERS = ("asc", "desc")
#: ``matched_by`` values of a ``compounds`` entry.
MATCH_REASONS = ("id", "inchikey", "structure", "name", "formula", "experiment", "drawn")

MAX_SEARCH_TEXT = 2000               # ``text`` of ``compounds``
MAX_NAME_TEXT = 1000                 # a stored name
DEFAULT_PAGE_SIZE = 24
MAX_PAGE_SIZE = 50
MAX_OFFSET = 10_000_000
#: At most this many experiments are listed per ``compounds`` entry
#: (``experiment_count`` is always the full number).
MAX_ITEM_EXPERIMENTS = 10

#: Error codes the host itself produces (besides the registry's own codes).
HOST_ERROR_CODES = (
    "bad_request",            # not an object, wrong types, unknown or missing params
    "unknown_op",
    "protocol_mismatch",      # request "v" differs from PROTOCOL_VERSION
    "frame_too_large",        # request frame over MAX_REQUEST_BYTES; the host then exits
    "response_too_large",     # result does not fit MAX_RESPONSE_BYTES even without thumbnails
    "confirmation_mismatch",  # register: the structure is not what the user confirmed
    "forbidden_caller",       # started by an add-on other than EXTENSION_ID; the host then exits
    "registry_missing",       # no registry at the configured place; the host never creates one
    "registry_changed",       # the configured registry changed since the host started; it then exits
    "internal_error",         # unexpected exception; details are in the host log only
    "recognition_not_installed",  # recognize: the optional recognition part is not installed
    "recognition_failed",     # recognize: the worker died, timed out or reported a model error
    "image_invalid",          # recognize: not base64 of a PNG, or a picture of unusable size
)

#: Keys of ``confirm`` in ``register``; each is the same-named key of
#: ``structure`` in the analysis the user confirmed.
CONFIRM_KEYS = ("inchikey", "stereo_mode", "key_digest")

#: Where the host took the registry home folder from.
HOME_SOURCES = ("host-config", "env", "default")

#: Keys of ``RegistryService.doctor()`` that ``ping`` returns.
PING_RESULT_KEYS = (
    "home", "db_path", "db_exists", "id_format", "default_stereo_mode", "stats", "integrity",
    "rdkit_version", "inchi_version", "chemistry_fingerprint", "python", "warnings",
    "name_generator", "files_folder",
)


class ProtocolError(RegistryError):
    """A request that breaks the protocol. ``request_id`` is the request's id
    when it could be read (so the error can be matched to its request)."""

    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None,
                 request_id: str | int | None = None):
        super().__init__(message, code=code)
        self.request_id = request_id


@dataclass(frozen=True)
class Request:
    """A validated request. ``params`` holds exactly the documented keys of the
    op; optional ones that were absent are present with value ``None`` (or
    ``[]`` for ``accept_ignored_stereo``)."""

    id: str | int
    op: str
    params: dict[str, Any]


# --------------------------------------------------------------------------- helpers

def is_safe_url(value: object) -> bool:
    """True for an absolute ``http(s)`` URL without whitespace or control
    characters. Stored experiment URLs are later shown as links, so anything
    else (``javascript:``, ``data:``, relative paths) is refused."""
    if not isinstance(value, str) or not value or len(value) > MAX_URL_TEXT:
        return False
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def _has_control(text: str, allow_newlines: bool) -> bool:
    for ch in text:
        code = ord(ch)
        if allow_newlines and ch in "\n\r\t":
            continue
        if code < 0x20 or code == 0x7F:
            return True
    return False


class _Params:
    """Reads documented keys from the params object and rejects the rest."""

    def __init__(self, raw: dict[str, Any], op: str, request_id: str | int):
        self.raw = raw
        self.op = op
        self.request_id = request_id
        self.seen: set[str] = set()

    def fail(self, message: str) -> ProtocolError:
        return ProtocolError(f"{self.op}: {message}", request_id=self.request_id)

    def text(self, name: str, *, required: bool, max_len: int, multiline: bool = False,
             blank_ok: bool = False) -> str | None:
        self.seen.add(name)
        value = self.raw.get(name)
        if value is None:
            if required:
                raise self.fail(f"'{name}' is required.")
            return None
        if not isinstance(value, str):
            raise self.fail(f"'{name}' must be text.")
        if len(value) > max_len:
            raise self.fail(f"'{name}' is too long (limit {max_len} characters).")
        if _has_control(value, allow_newlines=multiline):
            raise self.fail(f"'{name}' contains control characters.")
        if not value.strip():
            if blank_ok and not required:
                return None
            raise self.fail(f"'{name}' is blank.")
        return value

    def structure(self) -> dict[str, str | None]:
        molfile = self.text("molfile", required=False, max_len=MAX_STRUCTURE_CHARS, multiline=True)
        smiles = self.text("smiles", required=False, max_len=MAX_STRUCTURE_CHARS)
        if (molfile is None) == (smiles is None):
            raise self.fail("give exactly one structure: 'molfile' or 'smiles'.")
        return {"molfile": molfile, "smiles": smiles.strip() if smiles is not None else None}

    def product_index(self, *, required: bool) -> int | None:
        self.seen.add("product_index")
        value = self.raw.get("product_index")
        if value is None:
            if required:
                raise self.fail("'product_index' is required.")
            return None
        if isinstance(value, bool) or not isinstance(value, int) \
                or not 1 <= value <= MAX_PRODUCT_INDEX:
            raise self.fail(f"'product_index' must be a whole number from 1 to {MAX_PRODUCT_INDEX}.")
        return value

    def whole_number(self, name: str, *, default: int, minimum: int, maximum: int) -> int:
        self.seen.add(name)
        value = self.raw.get(name)
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int) \
                or not minimum <= value <= maximum:
            raise self.fail(f"'{name}' must be a whole number from {minimum} to {maximum}.")
        return value

    def flag(self, name: str, *, default: bool) -> bool:
        self.seen.add(name)
        value = self.raw.get(name)
        if value is None:
            return default
        if not isinstance(value, bool):
            raise self.fail(f"'{name}' must be true or false.")
        return value

    def percent(self, name: str) -> float | None:
        """A required key holding a yield in percent, or null."""
        self.seen.add(name)
        if name not in self.raw:
            raise self.fail(f"'{name}' is required (a number of percent, or null for none).")
        value = self.raw[name]
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise self.fail(f"'{name}' must be a number of percent or null.")
        number = float(value)
        if number != number or not 0 <= number <= MAX_YIELD_PERCENT:   # NaN, infinity, range
            raise self.fail(f"'{name}' must be from 0 to {MAX_YIELD_PERCENT} percent.")
        return round(number, 2)

    def choice(self, name: str, allowed: tuple[str, ...], *, default: str) -> str:
        value = self.text(name, required=False, max_len=MAX_ID_TEXT)
        if value is None:
            return default
        if value not in allowed:
            raise self.fail(f"'{name}' must be one of {', '.join(allowed)}.")
        return value

    def confirm(self) -> dict[str, str]:
        self.seen.add("confirm")
        value = self.raw.get("confirm")
        if not isinstance(value, dict) or set(value) != set(CONFIRM_KEYS):
            raise self.fail("'confirm' must be {\"inchikey\": ..., \"stereo_mode\": ..., "
                            "\"key_digest\": ...} from the analysis the user confirmed.")
        for key in CONFIRM_KEYS:
            item = value[key]
            if not isinstance(item, str) or not item or len(item) > MAX_REF_TEXT:
                raise self.fail(f"'confirm.{key}' must be non-empty text.")
        return {key: value[key] for key in CONFIRM_KEYS}

    def ignored_list(self) -> list[str]:
        self.seen.add("accept_ignored_stereo")
        value = self.raw.get("accept_ignored_stereo")
        if value is None:
            return []
        if not isinstance(value, list) or len(value) > MAX_IGNORED_ITEMS:
            raise self.fail("'accept_ignored_stereo' must be a list of texts.")
        for item in value:
            if not isinstance(item, str) or len(item) > MAX_IGNORED_ITEM_TEXT:
                raise self.fail("'accept_ignored_stereo' must be a list of texts.")
        return list(value)

    def done(self) -> None:
        unknown = sorted(set(self.raw) - self.seen)
        if unknown:
            raise self.fail(f"unknown parameter(s): {', '.join(unknown)}.")


def _params_ping(p: _Params) -> dict[str, Any]:
    return {}


def _params_analyze(p: _Params) -> dict[str, Any]:
    out: dict[str, Any] = p.structure()
    out["mode"] = p.text("mode", required=False, max_len=MAX_ID_TEXT)
    out["experiment_ref"] = p.text("experiment_ref", required=False, max_len=MAX_REF_TEXT,
                                   blank_ok=True)
    out["product_index"] = p.product_index(required=False)
    return out


def _params_register(p: _Params) -> dict[str, Any]:
    out: dict[str, Any] = p.structure()
    out["mode"] = p.text("mode", required=False, max_len=MAX_ID_TEXT)
    out["experiment_ref"] = p.text("experiment_ref", required=True, max_len=MAX_REF_TEXT)
    out["experiment_code"] = p.text("experiment_code", required=False, max_len=MAX_REF_TEXT,
                                    blank_ok=True)
    url = p.text("experiment_url", required=False, max_len=MAX_URL_TEXT, blank_ok=True)
    if url is not None and not is_safe_url(url):
        raise p.fail("'experiment_url' must be an absolute http(s) URL.")
    out["experiment_url"] = url
    out["product_index"] = p.product_index(required=True)
    out["confirm"] = p.confirm()
    out["accept_ignored_stereo"] = p.ignored_list()
    return out


def _params_find(p: _Params) -> dict[str, Any]:
    return {"id": p.text("id", required=True, max_len=MAX_REF_TEXT)}


def _params_compounds(p: _Params) -> dict[str, Any]:
    text = p.text("text", required=False, max_len=MAX_SEARCH_TEXT, blank_ok=True)
    molfile = p.text("molfile", required=False, max_len=MAX_STRUCTURE_CHARS, multiline=True,
                     blank_ok=True)
    smiles = p.text("smiles", required=False, max_len=MAX_STRUCTURE_CHARS, blank_ok=True)
    if molfile is not None and smiles is not None:
        raise p.fail("give at most one query structure: 'molfile' or 'smiles'.")
    return {
        "text": text.strip() if text is not None else None,
        "molfile": molfile,
        "smiles": smiles.strip() if smiles is not None else None,
        "match": p.choice("match", MATCH_MODES, default="substructure"),
        "order": p.choice("order", ORDERS, default="asc"),
        "offset": p.whole_number("offset", default=0, minimum=0, maximum=MAX_OFFSET),
        "limit": p.whole_number("limit", default=DEFAULT_PAGE_SIZE, minimum=1,
                                maximum=MAX_PAGE_SIZE),
    }


def _params_set_name(p: _Params) -> dict[str, Any]:
    core_stereo_id = p.text("core_stereo_id", required=True, max_len=MAX_REF_TEXT)
    if "name" not in p.raw:
        raise p.fail("'name' is required (text, or null to remove the stored name).")
    # Blank text is refused rather than read as "remove": removing needs an explicit null.
    name = p.text("name", required=False, max_len=MAX_NAME_TEXT)
    return {"core_stereo_id": core_stereo_id.strip(),
            "name": name.strip() if name is not None else None}


def _params_generate_name(p: _Params) -> dict[str, Any]:
    core_stereo_id = p.text("core_stereo_id", required=True, max_len=MAX_REF_TEXT)
    return {"core_stereo_id": core_stereo_id.strip(),
            "replace": p.flag("replace", default=False)}


def _params_set_yield(p: _Params) -> dict[str, Any]:
    return {
        "id": p.text("id", required=True, max_len=MAX_REF_TEXT).strip(),
        "experiment_ref": p.text("experiment_ref", required=True, max_len=MAX_REF_TEXT).strip(),
        "product_index": p.product_index(required=True),
        "isolated": p.percent("isolated"),
        "analytical": p.percent("analytical"),
    }


def _params_yields(p: _Params) -> dict[str, Any]:
    text = p.text("text", required=False, max_len=MAX_SEARCH_TEXT, blank_ok=True)
    return {
        "text": text.strip() if text is not None else None,
        "only_recorded": p.flag("only_recorded", default=False),
        "order": p.choice("order", ORDERS, default="asc"),
        "offset": p.whole_number("offset", default=0, minimum=0, maximum=MAX_OFFSET),
        "limit": p.whole_number("limit", default=DEFAULT_YIELD_PAGE_SIZE, minimum=1,
                                maximum=MAX_YIELD_PAGE_SIZE),
    }


def _params_publication(p: _Params) -> dict[str, Any]:
    return {"id": p.text("id", required=True, max_len=MAX_REF_TEXT).strip()}


def _params_set_publication(p: _Params) -> dict[str, Any]:
    full_id = p.text("id", required=True, max_len=MAX_REF_TEXT).strip()
    p.seen.update(("selected", "data"))
    if not isinstance(p.raw.get("selected"), bool):
        raise p.fail("'selected' is required and must be true or false.")
    if "data" not in p.raw:
        raise p.fail("'data' is required (the publication data, or null to keep what is stored).")
    data = p.raw["data"]
    if data is not None:
        from .publication import clean_publication_data   # late: publication imports this module
        try:
            data = clean_publication_data(data)
        except ValueError as exc:
            raise p.fail(f"'data' is not valid: {exc}") from None
    return {"id": full_id, "selected": p.raw["selected"], "data": data}


def _params_publications(p: _Params) -> dict[str, Any]:
    text = p.text("text", required=False, max_len=MAX_SEARCH_TEXT, blank_ok=True)
    return {
        "text": text.strip() if text is not None else None,
        "selected_only": p.flag("selected_only", default=True),
        "offset": p.whole_number("offset", default=0, minimum=0, maximum=MAX_OFFSET),
        "limit": p.whole_number("limit", default=MAX_PUBLICATION_PAGE_SIZE, minimum=1,
                                maximum=MAX_PUBLICATION_PAGE_SIZE),
    }


def _params_si_overview(p: _Params) -> dict[str, Any]:
    return {}


def _params_si_entry(p: _Params) -> dict[str, Any]:
    return {"core_stereo_id": p.text("core_stereo_id", required=True, max_len=MAX_REF_TEXT).strip()}


def _params_set_si_entry(p: _Params) -> dict[str, Any]:
    """``changes`` holds only the keys that were sent (None: reset to default)."""
    cs = p.text("core_stereo_id", required=True, max_len=MAX_REF_TEXT).strip()
    changes: dict[str, Any] = {}
    p.seen.update(("label", "procedure", "spectra"))
    if "label" in p.raw:
        label = p.raw["label"]
        if label is not None:
            if not isinstance(label, str) or len(label) > MAX_SI_LABEL or _has_control(label, False):
                raise p.fail(f"'label' must be one line of at most {MAX_SI_LABEL} characters, or null.")
            label = label.strip() or None
        changes["label"] = label
    if "procedure" in p.raw:
        text = p.raw["procedure"]
        if text is not None:
            if not isinstance(text, str) or len(text) > MAX_REACTION_LONG_TEXT \
                    or _has_control(text, True):
                raise p.fail("'procedure' must be text of at most "
                             f"{MAX_REACTION_LONG_TEXT} characters, or null.")
            text = text.replace("\r\n", "\n").replace("\r", "\n").strip() or None
        changes["procedure"] = text
    if "spectra" in p.raw:
        spectra = p.raw["spectra"]
        if spectra is not None:
            if not isinstance(spectra, list) or len(spectra) > MAX_SI_SPECTRA:
                raise p.fail(f"'spectra' must be a list of at most {MAX_SI_SPECTRA} items, or null.")
            refs: list[dict[str, str]] = []
            for item in spectra:
                if not isinstance(item, dict) or set(item) != {"full_id", "spectrum_key"} \
                        or not all(isinstance(item[k], str) and item[k].strip() for k in item) \
                        or len(item["full_id"]) > MAX_REF_TEXT \
                        or len(item["spectrum_key"]) > MAX_SPECTRUM_KEY:
                    raise p.fail("Each item of 'spectra' must be {\"full_id\", \"spectrum_key\"} (text).")
                ref = {"full_id": item["full_id"].strip(), "spectrum_key": item["spectrum_key"].strip()}
                if ref not in refs:
                    refs.append(ref)
            spectra = refs
        changes["spectra"] = spectra
    if not changes:
        raise p.fail("set_si_entry needs at least one of 'label', 'procedure', 'spectra'.")
    return {"core_stereo_id": cs, "changes": changes}


def _params_export_si(p: _Params) -> dict[str, Any]:
    fmt = p.text("format", required=True, max_len=10).strip()
    if fmt not in SI_FORMATS:
        raise p.fail(f"'format' must be one of {', '.join(SI_FORMATS)}.")
    return {"format": fmt, "open": p.flag("open", default=False)}


def _params_nmr_index(p: _Params) -> dict[str, Any]:
    return {"scan": p.flag("scan", default=False)}


_WINDOWS_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\[^\\/]+[\\/][^\\/]+)")


def _absolute_folder(path: str) -> bool:
    """A drive or UNC path; on macOS and Linux also a path from ``/``."""
    return bool(_WINDOWS_ABSOLUTE.match(path)) or (os.name != "nt" and path.startswith("/"))


def _params_set_nmr_settings(p: _Params) -> dict[str, Any]:
    """``changes`` holds only the keys that were sent (acronym None: unset)."""
    changes: dict[str, Any] = {}
    p.seen.update(("acronym", "folders"))
    if "acronym" in p.raw:
        acronym = p.raw["acronym"]
        if acronym is not None:
            if not isinstance(acronym, str):
                raise p.fail("'acronym' must be text or null.")
            acronym = acronym.strip()
            if not acronym:
                acronym = None
            elif not re.match(NMR_ACRONYM_PATTERN, acronym):
                raise p.fail("'acronym' must be a letter followed by letters or digits, "
                             "at most 10 characters (e.g. ABC).")
            else:
                acronym = acronym.upper()
        changes["acronym"] = acronym
    if "folders" in p.raw:
        folders = p.raw["folders"]
        if not isinstance(folders, list) or len(folders) > MAX_NMR_FOLDERS:
            raise p.fail(f"'folders' must be a list of at most {MAX_NMR_FOLDERS} folder paths.")
        cleaned: list[str] = []
        for item in folders:
            if not isinstance(item, str) or len(item) > MAX_NMR_FOLDER_TEXT \
                    or _has_control(item, False):
                raise p.fail("Each item of 'folders' must be one line of text "
                             f"of at most {MAX_NMR_FOLDER_TEXT} characters.")
            path = item.strip().strip('"').strip()
            if not path:
                continue
            if not _absolute_folder(path):
                raise p.fail(f"'{path}' is not an absolute folder path (like N:\\data\\nmr, "
                             "or /Volumes/nmr on a Mac).")
            cleaned.append(path)
        changes["folders"] = cleaned
    if not changes:
        raise p.fail("set_nmr_settings needs 'acronym' or 'folders'.")
    return {"changes": changes}


def _params_compound_files(p: _Params) -> dict[str, Any]:
    return {"core_stereo_id": p.text("core_stereo_id", required=True, max_len=MAX_REF_TEXT).strip()}


def _params_read_pdf(p: _Params) -> dict[str, Any]:
    core_stereo_id = p.text("core_stereo_id", required=True, max_len=MAX_REF_TEXT).strip()
    name = p.text("name", required=False, max_len=MAX_FILE_NAME)
    full_id = p.text("full_id", required=False, max_len=MAX_REF_TEXT)
    spectrum_key = p.text("spectrum_key", required=False, max_len=MAX_SPECTRUM_KEY)
    if (full_id is None) != (spectrum_key is None):
        raise p.fail("'full_id' and 'spectrum_key' go together.")
    if (name is None) == (full_id is None):
        raise p.fail("give exactly one of 'name' or 'full_id' with 'spectrum_key'.")
    return {
        "core_stereo_id": core_stereo_id,
        "name": name.strip() if name is not None else None,
        "full_id": full_id.strip() if full_id is not None else None,
        "spectrum_key": spectrum_key.strip() if spectrum_key is not None else None,
        "offset": p.whole_number("offset", default=0, minimum=0, maximum=MAX_PDF_BYTES),
    }


#: ``details.created`` of ``set_reaction``: local time with its UTC offset.
_CREATED = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}")


class _ReactionReader:
    """Validates the ``reaction`` object of ``set_reaction`` (see "Reactions")
    and returns a clean copy with every documented key present."""

    def __init__(self, p: _Params):
        self.p = p

    def fail(self, where: str, message: str) -> ProtocolError:
        return self.p.fail(f"'reaction{where}' {message}")

    def obj(self, value: object, where: str, keys: tuple[str, ...]) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise self.fail(where, "must be an object.")
        unknown = sorted(str(k) for k in set(value) - set(keys))
        if unknown:
            raise self.fail(where, f"has unknown key(s): {', '.join(unknown)}.")
        return value

    def text(self, value: object, where: str, *, multiline: bool = False,
             max_len: int = MAX_REACTION_TEXT) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise self.fail(where, "must be text or null.")
        if len(value) > max_len:
            raise self.fail(where, f"is too long (limit {max_len} characters).")
        if _has_control(value, allow_newlines=multiline):
            raise self.fail(where, "contains control characters.")
        if not value.strip():
            return None
        return value if multiline else value.strip()

    def number(self, value: object, where: str) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise self.fail(where, "must be a number or null.")
        number = float(value)
        if number != number or not 0 <= number <= MAX_REACTION_NUMBER:
            raise self.fail(where, "must be a finite number that is not negative.")
        return number

    def items(self, value: object, where: str) -> list[Any]:
        if not isinstance(value, list):
            raise self.fail(where, "must be a list.")
        if len(value) > MAX_REACTION_ROWS:
            raise self.fail(where, f"has more than {MAX_REACTION_ROWS} items.")
        return value

    def amounts(self, value: object, where: str) -> dict[str, Any] | None:
        if value is None:
            return None
        raw = self.obj(value, where, AMOUNT_KEYS)
        out: dict[str, Any] = {}
        for key in AMOUNT_KEYS:
            item = raw.get(key)
            out[key] = (self.text(item, f"{where}.{key}") if key.endswith("_unit")
                        else self.number(item, f"{where}.{key}"))
        return out

    def flag(self, value: object, where: str) -> bool | None:
        if value is None or isinstance(value, bool):
            return value
        raise self.fail(where, "must be true, false or null.")

    def long_text(self, value: object, where: str) -> str | None:
        """A "long text": line breaks and tabs kept (newlines as "\\n"),
        surrounding blank space removed; empty -> None."""
        text = self.text(value, where, multiline=True, max_len=MAX_REACTION_LONG_TEXT)
        if text is None:
            return None
        return text.replace("\r\n", "\n").replace("\r", "\n").strip()

    def row(self, raw: dict[str, Any], where: str) -> int:
        row = raw.get("row")
        if isinstance(row, bool) or not isinstance(row, int) or not 1 <= row <= MAX_PRODUCT_INDEX:
            raise self.fail(f"{where}.row", f"must be a whole number from 1 to {MAX_PRODUCT_INDEX}.")
        return row

    def molfile(self, value: object, where: str) -> str | None:
        return self.text(value, where, multiline=True, max_len=MAX_STRUCTURE_CHARS)

    _COMPONENT_NUMBERS = ("mw", "concentration", "density", "remaining_percent")

    def component(self, value: object, where: str) -> dict[str, Any]:
        raw = self.obj(value, where, COMPONENT_KEYS)
        out: dict[str, Any] = {"row": self.row(raw, where)}
        for key in ("name", "formula", "cas", "source_experiment_ref", "source_experiment_code"):
            out[key] = self.text(raw.get(key), f"{where}.{key}")
        out["molfile"] = self.molfile(raw.get("molfile"), f"{where}.molfile")
        out["actual"] = self.amounts(raw.get("actual"), f"{where}.actual")
        out["planned"] = self.amounts(raw.get("planned"), f"{where}.planned")
        for key in COMPONENT_OPTIONAL_KEYS:
            out[key] = (self.number(raw.get(key), f"{where}.{key}") if key in self._COMPONENT_NUMBERS
                        else self.text(raw.get(key), f"{where}.{key}", max_len=self._max_len(key)))
        return out

    @staticmethod
    def _max_len(key: str) -> int:
        """A SMILES may be longer than other one-line texts."""
        return MAX_REACTION_LONG_TEXT if key == "eln_smiles" else MAX_REACTION_TEXT

    _PRODUCT_NUMBERS = ("mw", "eq", "n", "m", "grade", "yield_analytical", "yield_isolated")

    def product(self, value: object, where: str) -> dict[str, Any]:
        raw = self.obj(value, where, PRODUCT_KEYS)
        out: dict[str, Any] = {"row": self.row(raw, where)}
        for key in PRODUCT_KEYS[1:]:
            item = raw.get(key)
            if key == "molfile":
                out[key] = self.molfile(item, f"{where}.molfile")
            elif key in self._PRODUCT_NUMBERS:
                out[key] = self.number(item, f"{where}.{key}")
            else:
                out[key] = self.text(item, f"{where}.{key}", max_len=self._max_len(key))
        return out

    def created(self, value: object, where: str) -> str | None:
        text = self.text(value, where)
        if text is None:
            return None
        ok = _CREATED.fullmatch(text) is not None
        if ok:
            try:
                datetime.fromisoformat(text)
            except ValueError:
                ok = False
        if not ok:
            raise self.fail(where, "must look like 2026-11-18T18:48:23+01:00 (local time with "
                                   "its offset) or be null.")
        return text

    def safety(self, value: object, where: str) -> dict[str, Any] | None:
        if value is None:
            return None
        raw = self.obj(value, where, SAFETY_KEYS)
        out: dict[str, Any] = {}
        for key in SAFETY_KEYS:
            item, at = raw.get(key), f"{where}.{key}"
            out[key] = (self.flag(item, at) if key in SAFETY_FLAGS
                        else self.long_text(item, at) if key in SAFETY_LONG_TEXTS
                        else self.text(item, at))
        return out

    def details(self, value: object, where: str) -> dict[str, Any] | None:
        if value is None:
            return None
        raw = self.obj(value, where, DETAILS_KEYS)
        missing = [k for k in DETAILS_KEYS if k not in raw]
        if missing:
            raise self.fail(where, f"lacks the key(s): {', '.join(missing)} (null is allowed).")
        out: dict[str, Any] = {}
        for key in DETAILS_KEYS:
            item, at = raw[key], f"{where}.{key}"
            if key == "created":
                out[key] = self.created(item, at)
            elif key == "product_retained":
                out[key] = self.flag(item, at)
            elif key == "safety":
                out[key] = self.safety(item, at)
            elif key in DETAILS_LONG_TEXTS:
                out[key] = self.long_text(item, at)
            else:
                out[key] = self.text(item, at)
        return out

    def solvent(self, value: object, where: str) -> dict[str, Any]:
        raw = self.obj(value, where, SOLVENT_KEYS)
        name = self.text(raw.get("name"), f"{where}.name")
        if name is None:
            raise self.fail(f"{where}.name", "is required.")
        return {"name": name, "volume": self.number(raw.get("volume"), f"{where}.volume"),
                "unit": self.text(raw.get("unit"), f"{where}.unit")}

    def read(self, value: object) -> dict[str, Any]:
        raw = self.obj(value, "", REACTION_KEYS)
        for key in ("reactants", "reagents", "solvents"):
            if key not in raw:
                raise self.fail(f".{key}", "is required (a list, possibly empty).")
        out: dict[str, Any] = {
            "reactants": [self.component(v, f".reactants[{i}]")
                          for i, v in enumerate(self.items(raw["reactants"], ".reactants"))],
            "reagents": [self.component(v, f".reagents[{i}]")
                         for i, v in enumerate(self.items(raw["reagents"], ".reagents"))],
            "products": [self.product(v, f".products[{i}]")
                         for i, v in enumerate(self.items(raw.get("products", []), ".products"))],
            "solvents": [self.solvent(v, f".solvents[{i}]")
                         for i, v in enumerate(self.items(raw["solvents"], ".solvents"))],
            "temperature": self.text(raw.get("temperature"), ".temperature"),
        }
        ref = raw.get("reference_amount")
        if ref is None:
            out["reference_amount"] = None
        else:
            r = self.obj(ref, ".reference_amount", ("value", "unit"))
            amount = self.number(r.get("value"), ".reference_amount.value")
            out["reference_amount"] = (None if amount is None else
                                       {"value": amount,
                                        "unit": self.text(r.get("unit"), ".reference_amount.unit")})
        shown = raw.get("amounts_shown")
        if shown is not None and shown not in AMOUNTS_SHOWN:
            raise self.fail(".amounts_shown", f"must be one of {', '.join(AMOUNTS_SHOWN)} or null.")
        out["amounts_shown"] = shown
        out["details"] = self.details(raw.get("details"), ".details")
        return out


def _params_set_reaction(p: _Params) -> dict[str, Any]:
    out: dict[str, Any] = {
        "experiment_ref": p.text("experiment_ref", required=True, max_len=MAX_REF_TEXT).strip(),
    }
    code = p.text("experiment_code", required=False, max_len=MAX_REF_TEXT, blank_ok=True)
    out["experiment_code"] = code.strip() if code is not None else None
    url = p.text("experiment_url", required=False, max_len=MAX_URL_TEXT, blank_ok=True)
    if url is not None and not is_safe_url(url):
        raise p.fail("'experiment_url' must be an absolute http(s) URL.")
    out["experiment_url"] = url
    p.seen.add("reaction")
    if "reaction" not in p.raw:
        raise p.fail("'reaction' is required.")
    out["reaction"] = _ReactionReader(p).read(p.raw["reaction"])
    return out


def _params_set_limiting(p: _Params) -> dict[str, Any]:
    experiment_ref = p.text("experiment_ref", required=True, max_len=MAX_REF_TEXT).strip()
    p.seen.add("row")
    if "row" not in p.raw:
        raise p.fail("'row' is required (a reactant row number, or null for automatic).")
    row = p.raw["row"]
    if row is not None and (isinstance(row, bool) or not isinstance(row, int)
                            or not 1 <= row <= MAX_PRODUCT_INDEX):
        raise p.fail(f"'row' must be a whole number from 1 to {MAX_PRODUCT_INDEX}, or null.")
    return {"experiment_ref": experiment_ref, "row": row}


def _params_route(p: _Params) -> dict[str, Any]:
    return {"core_stereo_id": p.text("core_stereo_id", required=True, max_len=MAX_REF_TEXT).strip(),
            "open": p.flag("open", default=True)}


def _params_retire(p: _Params) -> dict[str, Any]:
    return {
        "id": p.text("id", required=True, max_len=MAX_REF_TEXT),
        "reason": p.text("reason", required=True, max_len=MAX_REASON_TEXT, multiline=True),
    }


def _params_recognition_status(p: _Params) -> dict[str, Any]:
    return {"start": p.flag("start", default=False)}


def _params_recognize(p: _Params) -> dict[str, Any]:
    # Not p.text(): the image is long, and what is in it (base64, PNG, size) is
    # checked by the host when it decodes it (``image_invalid``). Its content
    # never appears in a message.
    p.seen.add("image")
    image = p.raw.get("image")
    if image is None:
        raise p.fail("'image' is required.")
    if not isinstance(image, str):
        raise p.fail("'image' must be text (base64 of a PNG).")
    if not image:
        raise p.fail("'image' is empty.")
    if len(image) > MAX_IMAGE_BASE64_CHARS:
        raise p.fail(f"'image' is too long (limit {MAX_IMAGE_BASE64_CHARS} characters).")
    mode = p.text("mode", required=True, max_len=MAX_ID_TEXT)
    if mode not in RECOGNITION_MODES:
        raise p.fail(f"'mode' must be one of {', '.join(RECOGNITION_MODES)}.")
    return {"image": image, "mode": mode}


def _params_describe_structures(p: _Params) -> dict[str, Any]:
    p.seen.add("structures")
    value = p.raw.get("structures")
    if value is None:
        raise p.fail("'structures' is required.")
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_DESCRIBE_STRUCTURES:
        raise p.fail(f"'structures' must be a list of 1 to {MAX_DESCRIBE_STRUCTURES} structures.")
    out: list[dict[str, str | None]] = []
    for index, item in enumerate(value):
        where = f"structures[{index}]"
        if not isinstance(item, dict):
            raise p.fail(f"'{where}' must be an object.")
        unknown = sorted(str(k) for k in set(item) - {"molfile", "smiles"})
        if unknown:
            raise p.fail(f"'{where}' has unknown key(s): {', '.join(unknown)}.")
        molfile, smiles = item.get("molfile"), item.get("smiles")
        if (molfile is None) == (smiles is None):
            raise p.fail(f"'{where}': give exactly one structure: 'molfile' or 'smiles'.")
        key, text, multiline = (("molfile", molfile, True) if molfile is not None
                                else ("smiles", smiles, False))
        if not isinstance(text, str):
            raise p.fail(f"'{where}.{key}' must be text.")
        if len(text) > MAX_STRUCTURE_CHARS:
            raise p.fail(f"'{where}.{key}' is too long (limit {MAX_STRUCTURE_CHARS} characters).")
        if _has_control(text, allow_newlines=multiline):
            raise p.fail(f"'{where}.{key}' contains control characters.")
        if not text.strip():
            raise p.fail(f"'{where}.{key}' is blank.")
        out.append({"molfile": molfile, "smiles": smiles.strip() if smiles is not None else None})
    return {"structures": out}


def _chemdraw_molfile(p: _Params, molfile: object, spot: str) -> None:
    if not isinstance(molfile, str):
        raise p.fail(f"'{spot}' must be text (a molfile).")
    if len(molfile) > MAX_STRUCTURE_CHARS:
        raise p.fail(f"'{spot}' is too long (limit {MAX_STRUCTURE_CHARS} characters).")
    if _has_control(molfile, allow_newlines=True):
        raise p.fail(f"'{spot}' contains control characters.")
    if not molfile.strip():
        raise p.fail(f"'{spot}' is blank.")


def _chemdraw_step(p: _Params, value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise p.fail(f"'{where}' must be an object.")
    unknown = sorted(str(k) for k in set(value) - set(CHEMDRAW_STEP_KEYS))
    if unknown:
        raise p.fail(f"'{where}' has unknown key(s): {', '.join(unknown)}.")
    out: dict[str, Any] = {}
    for key in ("reactants", "agents", "products"):
        items = value.get(key)
        if items is None:
            if key != "agents":
                raise p.fail(f"'{where}.{key}' is required (a list of molfiles, possibly empty).")
            items = []
        if not isinstance(items, list):
            raise p.fail(f"'{where}.{key}' must be a list of molfiles.")
        if len(items) > MAX_CHEMDRAW_STEP_MOLECULES:
            raise p.fail(f"'{where}.{key}' has more than {MAX_CHEMDRAW_STEP_MOLECULES} items.")
        for index, molfile in enumerate(items):
            _chemdraw_molfile(p, molfile, f"{where}.{key}[{index}]")
        out[key] = list(items)
    if not out["reactants"] and not out["products"]:
        raise p.fail(f"'{where}' needs at least one reactant or product.")
    lines = value.get("conditions")
    if lines is None:
        lines = []
    if not isinstance(lines, list):
        raise p.fail(f"'{where}.conditions' must be a list of text lines.")
    if len(lines) > MAX_CHEMDRAW_CONDITION_LINES:
        raise p.fail(f"'{where}.conditions' has more than {MAX_CHEMDRAW_CONDITION_LINES} lines.")
    kept: list[str] = []
    for index, line in enumerate(lines):
        spot = f"{where}.conditions[{index}]"
        if not isinstance(line, str):
            raise p.fail(f"'{spot}' must be text.")
        if len(line) > MAX_REACTION_TEXT:
            raise p.fail(f"'{spot}' is too long (limit {MAX_REACTION_TEXT} characters).")
        if _has_control(line, allow_newlines=False):
            raise p.fail(f"'{spot}' contains control characters (one line of text each).")
        if line.strip():
            kept.append(line.strip())
    out["conditions"] = kept
    return {key: out[key] for key in CHEMDRAW_STEP_KEYS}


def _params_reaction_to_chemdraw(p: _Params) -> dict[str, Any]:
    p.seen.update(("steps", "molecules"))
    value, molecules = p.raw.get("steps"), p.raw.get("molecules")
    if (value is None) == (molecules is None):
        raise p.fail("Give exactly one of 'steps' and 'molecules'.")
    if molecules is not None:
        if not isinstance(molecules, list) or not 1 <= len(molecules) <= MAX_CHEMDRAW_MOLECULES:
            raise p.fail(f"'molecules' must be a list of 1 to {MAX_CHEMDRAW_MOLECULES} molfiles.")
        for index, molfile in enumerate(molecules):
            _chemdraw_molfile(p, molfile, f"molecules[{index}]")
        return {"steps": [], "molecules": list(molecules)}
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_CHEMDRAW_STEPS:
        raise p.fail(f"'steps' must be a list of 1 to {MAX_CHEMDRAW_STEPS} steps.")
    return {"steps": [_chemdraw_step(p, step, f"steps[{index}]")
                      for index, step in enumerate(value)], "molecules": []}


_PARAM_READERS = {
    "ping": _params_ping,
    "analyze": _params_analyze,
    "register": _params_register,
    "retire": _params_retire,
    "find": _params_find,
    "compounds": _params_compounds,
    "set_name": _params_set_name,
    "generate_name": _params_generate_name,
    "set_yield": _params_set_yield,
    "yields": _params_yields,
    "publication": _params_publication,
    "set_publication": _params_set_publication,
    "publications": _params_publications,
    "si_overview": _params_si_overview,
    "si_entry": _params_si_entry,
    "set_si_entry": _params_set_si_entry,
    "export_si": _params_export_si,
    "nmr_index": _params_nmr_index,
    "set_nmr_settings": _params_set_nmr_settings,
    "compound_files": _params_compound_files,
    "read_pdf": _params_read_pdf,
    "set_reaction": _params_set_reaction,
    "route": _params_route,
    "set_limiting": _params_set_limiting,
    "recognition_status": _params_recognition_status,
    "recognize": _params_recognize,
    "describe_structures": _params_describe_structures,
    "reaction_to_chemdraw": _params_reaction_to_chemdraw,
}


def _request_id(message: object) -> str | int | None:
    """The request id if it is usable, else None (never raises)."""
    if not isinstance(message, dict):
        return None
    value = message.get("id")
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and 0 <= value <= 2**53:
        return value
    if isinstance(value, str) and 1 <= len(value) <= MAX_ID_TEXT \
            and not _has_control(value, allow_newlines=False):
        return value
    return None


def parse_request(message: object) -> Request:
    """Validate a decoded JSON message. Raises :class:`ProtocolError` (with
    ``request_id`` set whenever the id was readable)."""
    request_id = _request_id(message)
    if not isinstance(message, dict):
        raise ProtocolError("A request must be a JSON object.")
    if request_id is None:
        raise ProtocolError(f"'id' must be text of 1..{MAX_ID_TEXT} characters or a "
                            "non-negative whole number.")
    unknown = sorted(set(message) - {"id", "v", "op", "params"})
    if unknown:
        raise ProtocolError(f"Unknown request field(s): {', '.join(map(str, unknown))}.",
                            request_id=request_id)
    op = message.get("op")
    if not isinstance(op, str) or op not in OPS:
        shown = op if isinstance(op, str) and len(op) <= MAX_ID_TEXT else "?"
        raise ProtocolError(f"Unknown operation {shown!r}; known: {', '.join(OPS)}.",
                            code="unknown_op", request_id=request_id)
    version = message.get("v")
    if op != "ping" and (isinstance(version, bool) or version != PROTOCOL_VERSION):
        raise ProtocolError(
            f"The extension speaks protocol version {version!r}, the host version "
            f"{PROTOCOL_VERSION}. Rebuild and reload the extension, or re-run the installer, "
            "so that both come from the same version of the project.",
            code="protocol_mismatch", request_id=request_id)
    raw = message.get("params", {})
    if not isinstance(raw, dict):
        raise ProtocolError(f"{op}: 'params' must be an object.", request_id=request_id)
    reader = _Params(raw, op, request_id)
    params = _PARAM_READERS[op](reader)
    reader.done()
    return Request(id=request_id, op=op, params=params)


def ok_response(request_id: str | int | None, result: dict[str, Any]) -> dict[str, Any]:
    return {"id": request_id, "ok": True, "result": result}


def error_response(request_id: str | int | None, error: dict[str, Any]) -> dict[str, Any]:
    """``error`` is ``RegistryError.to_dict()`` or ``{"code", "message"}``."""
    return {"id": request_id, "ok": False, "error": error}
