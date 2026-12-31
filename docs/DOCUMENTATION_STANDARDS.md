# Documentation standards

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-00-001 |
| Title | Documentation standards |
| Document version | v1.1.3 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | draft |
| Audience | Maintainers, contributors and reviewers |
| Owner | Platform Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | ADR-0011 and the production plan |
| Confidentiality | Public |
| Last reviewed | pending |
| Next-review trigger | Every collection release or change to documentation controls |
| Requirements and evidence | Document register, Git history and documentation checks |

The [Handbook](HANDBOOK.md) routes readers by task. The [Master Index](MASTER_INDEX.md)
lists controlled documents. The [register](document-register.json) owns the
metadata and release history. [ADR-0011](adr/ADR-0011-document-control.md)
records the decision. The [lifecycle plan](SOFTWARE_LIFECYCLE_PLAN.md)
governs product releases.

## Choose the reader’s goal

Use [Diátaxis](https://diataxis.fr/) to choose a form. Give each guide a
primary purpose. Use linked sections for secondary needs.

| Form | Reader’s goal | Include |
|---|---|---|
| Tutorial | Learn through a first successful exercise | Safe inputs, guided steps, expected observations and a stopping point |
| How-to | Complete a specific task | Prerequisites, commands, checks, recovery and escalation |
| Reference | Look up an exact fact | Supported values, defaults, limits, errors and the owning contract |
| Explanation | Understand a decision | Context, tradeoffs, boundaries and consequences |

Keep policies, decision records and dated evidence identifiable by kind.
Use [Google’s developer documentation style](https://developers.google.com/style)
and the [Microsoft Writing Style Guide](https://learn.microsoft.com/en-us/style-guide/welcome/).
Write in active voice and present tense for current behavior. Use inclusive
language, short sections, descriptive links and copy-ready commands. Name
the shell, directory and expected result. Use placeholders for credentials.

Use [C4](https://c4model.com/) context, container and component views where
they clarify the system. Prefer Mermaid with a text equivalent. Show trust
boundaries, data movement and failure paths. Link diagrams to the relevant
source revision. Use [OpenAPI](openapi.yaml) for API reference and check it
against routes and tests. Apply [WCAG](https://www.w3.org/TR/WCAG22/)
considerations including logical headings, meaningful alt text, readable
contrast and labels independent of color.

## Establish what is true

Code determines behavior. Dated evidence establishes what ran, where and
against which build. Record discrepancies with the source, evidence, affected
claim and unresolved question. Correct the guide or mark the claim pending.
Describe planned work only as a plan. A synthetic trace supports a walkthrough
of that fixture. Installed acceptance requires the exact installer and its
own results.

Update affected guidance in the same change as behavior, APIs, configuration,
data handling or operator workflows. Review commands, screenshots and links.
Record the tested revision and artifact hash for release-specific claims.
Keep generated evidence in reports and link to it from [evidence navigation](evidence/README.md).

## Control a document

Use the table at the top of this document as the template. Require Title,
Document ID, Document version, Last updated, Status, Audience and Owner.
Retain product version, assurance status, approver, source of authority,
confidentiality, last review, review trigger and requirements/evidence.
Use YYYY-MM-DD for dates. Pending review uses `pending` for Last reviewed.
Generated and historical material may use simplified headers with full
metadata in the register. Keep original evidence intact.

- Assign new IDs as DLE-section-serial, such as DLE-00-001. Retain legacy
  IDs and keep the original ID across moves. Never recycle an ID.
- Register active subpackage and component documentation outside `docs/`
  (`core/mcp/`, `deploy/`, `evals/`, `examples/`, `frontend/`,
  `scripts/demos/`, `sdk/`, `tests/`, `.githooks/`) in
  `docs/document-register.json` as non-canonical `Reference` entries with
  permanent `DLE-<section>-<serial>` IDs and standardized
  `## Document control` headers (preserving `ADR-0011`'s 32-canonical-doc cap).
- Use major.minor.patch for each document. Increment major for incompatible
  instructions, minor for new workflows and patch for corrections. The
  register stores the number without the display prefix v.
- Use YYYY.MM.DD.N for the collection. Increase N for each release on the
  same day. One collection can contain many revisions. The [history](DOCUMENTATION_CHANGELOG.md)
  records each changed ID and revision. The application has its own [change log](../CHANGELOG.md).
- Use Draft for provisional work, In Review for technical verification,
  Canonical for approved guidance and Reference for lookup material.
  Historical preserves context, Superseded identifies a replacement and
  Archived marks retained material outside the current reading path.
- Keep assurance explicit. A reviewed procedure can remain qualification_only.
  Record reviewer, date, evidence and the exact content hash for approval.
  Reopen review after substantive changes. Automated checks establish consistency.

## Add, revise or retire

1. Check the [index](MASTER_INDEX.md) for an existing owner. Extend the
   existing guide when possible. A new canonical document requires an
   approved decision covering owner, audience, lifecycle, requirement and cap.
2. Add a register record or update the existing one. Set its section, kind,
   owner, title, path, status, revision and date. Match the header. For a move,
   retain the ID and record the old path in the release history.
3. For retirement, record both supersession links. Move superseded, historical
   or completed planning material under [archive](archive/README.md) after
   reviewing inbound links and evidence. Preserve filenames, dates, context
   and hashes. Obtain a new closure review for each move.
4. If the installer, route inventory, environment keys or provider manifest
   change, run `python scripts/generate_documentation_contract_index.py`
   before the collection update. Check the [contract index](generated/PRODUCTION_CONTRACT_INDEX.md)
   against its inputs and bump DLE-90-006 if it changes.
5. From the repository root, use the next collection number and a specific
   change note. Commit the source, register and generated views together.
   The PowerShell example derives the next number from the local date and
   the latest collection. Replace the example note with your change.

```powershell
$current = (Get-Content -Raw docs/DOCS_VERSION.json | ConvertFrom-Json).version
$today = Get-Date -Format 'yyyy.MM.dd'
$next = if ($current.StartsWith("$today.")) { 1 + [int]$current.Split('.')[-1] } else { 1 }
python scripts/document_control.py update --release "$today.$next" --note "Clarify the first-run checks"
if ($LASTEXITCODE -ne 0) { throw 'Documentation update failed' }
python scripts/document_control.py check
```

The check verifies headers, IDs, hashes, local files and Markdown section
links, revisions and generated views. Keep the setup, user, evidence and
atlas navigation headers in sync with their register entries.
Use `--base HEAD` to compare against a previous Git revision. CI uses the
pull request base. Resolve discrepancies before requesting review.

## Refresh the offline explorer

The [atlas](atlas/README.md) pairs the synthetic corpus with a specific
[saved preflight](../reports/evals/stage4-preflight.json). Keep the report
intact. Review a replacement run for synthetic inputs, mock execution,
source commit, case coverage and absence of private data. Record the
reviewed report's SHA-256 with LF line endings in `report_sha256_lf` on
DLE-04-002. The generator compares the corpus hash with the run's provenance.
It stops on a mismatch. Update the case labels and stage descriptions in
[`scripts/architecture_atlas.html`](../scripts/architecture_atlas.html)
when needed. Run the collection update, then check each outcome, citation
target and failure stage in the generated local file with networking off.
