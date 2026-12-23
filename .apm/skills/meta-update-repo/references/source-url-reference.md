# Source URL Reference

How `llmctl-check-updates` ([check_updates.py](../../../../src/llmctl/check_updates.py)) finds, parses and judges provenance URLs. What to *write* in a provenance block — which key a source belongs under, the forms to choose, what `fidelity`, `license`, `took` and `tracking` mean, when a pin may move, where a reference page or a script declares its upstream, how to cite a book — is authoring guidance owned by [meta-steering's provenance reference](../../../../packages/baseline/.apm/skills/meta-steering/references/provenance.md). This file covers only what the tooling does with it.

## Two modes, one parse

| Mode | Key read | Command |
| --- | --- | --- |
| adapted content (default) | `metadata.provenance.adaptedFrom`: ordinary adaptations and borrowed material | `uv run llmctl-check-updates --repo .` |
| binding sources | `metadata.provenance.authoritativeSpec`: format specifications, technical contracts, operational requirements, organizational standards | the same, with `--specs` |

Both modes parse through [provenance.py](../../../../src/llmctl/core/provenance.py), the same parse the `licences` gate uses.

- **Files read:** every `*.md` or `*.markdown` file, in any case, under `packages/` and `.apm/` that declares provenance, so primitives (`SKILL.md`, `*.agent.md`, `*.instructions.md`, `*.prompt.md`) and `references/*.md` pages alike. A reference page declares its own upstream and `SKILL.md` never stands in for it, so each is a row on its own file. Non-Markdown files (scripts, assets, templates) carry no frontmatter and are never read: a source-derived one is attributed in its owning Markdown file's entry, and the row is that file's. `apm_modules/` and the deploy mirrors (`.claude/`, `.agents/`, `.codex/`, `.github/`) are skipped. An authored `build/` or `LICENSES/` directory is read: the tooling writes those at the repository root and inside bundles, outside these trees.
- **Scoping:** `--include PATTERN` keeps matching paths and `--exclude PATTERN` (repeatable) drops them. A pattern with no `*`, `?` or `[` is a substring match; one with a wildcard is a whole-path, case-sensitive glob where `*` spans `/`. Every `llmctl-*` command that filters paths uses this matcher.
- **Output:** the text report prints status, file, source, reason and recommendation. `kind` (the provenance key), `took`, `license`, `fidelity` and the [row fields](#rows) below are **only in `--json`**, so a review needs `--json`.
- **Ownership:** the filters partition the files, so each is audited once. `meta-refresh-steering` includes the `meta-steering/` and `meta-harness/` directories, and `meta-update-repo` phase D excludes those same two and `meta-update-models/`; a reference page under any of them goes with its skill.
- **Exit code:** 1 only when no source matched the filters. Every per-URL failure is a row, never an exit code.

## Accepted forms

Both keys accept the same three forms, and they may be mixed within one array:

```yaml
metadata:
  provenance:
    adaptedFrom: "https://github.com/owner/repo/blob/main/path/to/file.md"   # one URL
    authoritativeSpec:
      - "https://example.com/spec"                                             # array of URLs
      - url: "https://github.com/owner/repo/blob/main/path/to/file.md"         # object form
        license: MIT
        fidelity: partly-derived
        took: "The X contract and the Y ordering rule."
```

Parser facts:

- An array produces one row per URL, each compared with its own pin. Local commits and file dates play no part.
- `license`, `fidelity` and `took` are read as YAML strings. Block scalars (`|`, `>`) parse; a multi-line `took` arrives with its newlines intact.
- An absent `fidelity` defaults to `largely-derived` under `adaptedFrom`, and to `inspiration-only` under `authoritativeSpec` for a bare URL and for an object entry with no `took`. That default decides whether the `licences` gate requires a `license`. An `authoritativeSpec` object entry that records `took` with no `fidelity` is a `licences` error: the gate never infers a fidelity from `took`.
- `took` is carried into the row and nothing else: the audit does not read it, so it cannot narrow what a row recommends. What a row calls for depends on the key: `update_available` under `adaptedFrom` recommends `review_and_merge_from_upstream` (`bootstrap_review_and_merge_from_upstream` for a bootstrap), and under `authoritativeSpec` it recommends `assess_all_normative_content` (`bootstrap_assess_all_normative_content`), whichever host the source is on.
- A script re-synced from upstream keeps flagging until the pin on the Markdown file that names it is moved.

**What the parser reports instead of reading.** Provenance is read only from `metadata.provenance`, a non-empty mapping that holds `adaptedFrom`, `authoritativeSpec` or both. An entry read from there is *tracked*: the `licences` gate checks its licence, the generated notices carry it, and the drift audit reads it. Each shape below is reported as malformed, as a `licences` error whose message ends with the consequence shown, and the parser does not read it:

| Reported | The message ends |
| --- | --- |
| A provenance block outside `metadata.provenance`, anywhere in the frontmatter: a `provenance` block at the top level, `adaptedFrom` or `authoritativeSpec` at the top level or directly under `metadata`, or any of them nested deeper (`metadata.metadata.provenance`). Case, separator, dotted and near-miss spellings count (`Provenance`, `metadata_provenance`, `provenace`, `Metadata`, a single dotted key such as `metadata.provenance.adaptedFrom:`). It is reported even beside a valid `metadata.provenance`, which is still read | nothing in it is tracked |
| A `metadata` holding a value that is not a mapping (an empty `metadata:` is not reported), or a `metadata.provenance` that is a string, a list, a number, null or `{}` | nothing in it is tracked |
| A key under `metadata.provenance` other than `adaptedFrom` and `authoritativeSpec`, such as `adapted_from` or `license`. The keys beside it are still read | nothing in it is tracked |
| A key whose value is neither a URL nor a list, or is an empty list | nothing in it is tracked |
| An entry with no `url`, or whose `url` is not a string | this entry is not tracked |
| A field on an object entry other than `url`, `license`, `fidelity`, `took` and `tracking`, such as `licence`, `fidelty` or `Took`. The message names the allowed fields, and the nearest when one is close; for a tracking field such as `revision`, it says the field belongs inside `tracking` | the field is ignored, so the entry is judged without it (this entry is not tracked, when it also has no `url`) |
| A `license`, `fidelity` or `took` that is not a string: a list, a mapping, a boolean, a number or a date. YAML 1.1 reads an unquoted `took: no` as `false` | the field is ignored, so the entry is judged without it |
| The file's own licence anywhere but the top-level `license` field: `metadata.license`, `metadata.licence`, or a top-level `licence`, `License` or `licenses` | it stays `<licence>`, the declared top-level `license` or else the repo default |
| Frontmatter that does not parse as YAML | none of this frontmatter is read, so the file declares no provenance and no licence |
| A fence the parser cannot read: a byte order mark, leading whitespace or a blank line before the opening `---`, an opening line such as `--- # x`, a closing `---` that is missing, or one that is indented | none of this frontmatter is read, so the file declares no provenance and no licence |
| Frontmatter that is a list or a scalar, not a mapping of keys | none of this frontmatter is read, so the file declares no provenance and no licence |
| A key set more than once in the frontmatter, such as a second `metadata:` or `provenance:` | the parser keeps the last value, so the earlier one is ignored |
| A `url` that is not one absolute `http(s)` URL: a relative path, another scheme, no host, or two URLs in one string. The message names the entry | this entry is not tracked |
| One URL under both `adaptedFrom` and `authoritativeSpec` in one file | it is judged under both keys, so one entry is redundant |
| A YAML node that an entry shares through an anchor and alias, merge keys included: with another place in the frontmatter, another entry or itself. The entry is still read; the message names the anchor, and `llmctl-accept-source` refuses the file | a revision recorded there would change both |

The drift audit and the notices never read these messages: whatever is not tracked is absent from both, **without a row**. Run `uv run llmctl-check --repo . --only licences` after editing a provenance block. It is the only place these show.

### `tracking` shape

The parser checks placement, names and value types, not which providers exist. These are `licences` errors too:

| Reported | The message ends |
| --- | --- |
| A `tracking` that is not a non-empty mapping | `tracking` is ignored, so the source reads as not yet checked |
| An unknown field inside `tracking`, or `url`, `license`, `fidelity` or `took` there | the field is ignored, so the source is read without it |
| A `type`, `track` or `revision` that is empty or not a string (an unquoted number or date) | the field is ignored, so the source is read without it |
| An `attachmentVersions` that is not a mapping of non-empty string IDs to positive integers. One bad item discards the whole mapping | the field is ignored, so the source is read without it |

A `revision` lost this way leaves a readable source `unpinned`.

## Types and provider rules

| URL host | Declared `tracking.type` | Read as |
| --- | --- | --- |
| `github.com` | none or `git` | `git` |
| `github.com` | `unknown`, on a URL in none of the [GitHub forms](#github-urls) | `unknown`: no provider reads it |
| `github.com` | anything else | error: contradicts the URL |
| any other | none or `web` | `web` |
| any other | `unknown` | `unknown`: no provider reads it |
| any other | `git` | error: the git provider reads `github.com` only |
| any other | a name no provider has | error: unknown type |

The `provenance` gate (`llmctl-check-provenance`, [check_provenance.py](../../../../src/llmctl/check_provenance.py)) applies these offline to every declaration:

| Type | Rejected |
| --- | --- |
| `git` | a URL in none of the [GitHub forms](#github-urls) (the message names `tracking: {type: unknown}`); a `track` other than `releases`; a `revision` that is not 40 lowercase hex digits; `attachmentVersions`; on a commit-SHA URL, `track: releases` or a `revision` naming another commit |
| `web` | a URL with no readable host; any `track`; a `revision` not shaped `2026-01-02T03:04:05Z`; `attachmentVersions` |
| `unknown` | any pin; any `track` |
| any | one URL declared twice under one key in a file |

The audit does not observe a declaration that breaks a type or provider rule: its row is `not_trackable`, reason `invalid_declaration: <problems>`, recommendation `fix_provenance_declaration`. A repeated URL is not such a rule, so each copy still gets a row.

## GitHub URLs

Either key, any mode, when the host is `github.com`:

| URL | Read as |
| --- | --- |
| `https://github.com/{owner}/{repo}` | the default branch, whole repository |
| `https://github.com/{owner}/{repo}/blob/{ref}/{path}` | one file at `ref` |
| `https://github.com/{owner}/{repo}/tree/{ref}/{path}` | one directory at `ref` |

Anything else on `github.com`, such as an issue, release, wiki or discussion page, fails the `provenance` gate ("Unsupported GitHub URL structure") and is a `not_trackable` row with reason `invalid_declaration`, unless it is declared `tracking: {type: unknown}`, which keeps it listed and unread.

| Step | Detail |
| --- | --- |
| Commit-SHA ref | A full 40-hex `{ref}` fixes the revision: `up_to_date`, reason `url_names_a_commit`, no history read and no pin needed. It stays so forever; re-pin such a permalink deliberately when what it describes moves on |
| Commit-SHA probe | `contents/{path}` at the commit, or for a URL with no path the newest commit at it. A 404, a refusal or any other failure leaves the verdict and sets the row's `warning`: `source_does_not_answer: not_found` or `source_does_not_answer: <API error>` |
| Ref | The URL's `{ref}`, or with `track: releases` the latest release's tag (no published release: `fetch_failed`, reason `no_published_release`) |
| Path probe | For any other ref, `contents/{path}` at it; a 404 is `source_missing`. Without the probe a deleted path would report the commit that deleted it. A URL with no path skips it, so a repository that is gone is `fetch_failed` |
| Current revision | The newest commit touching `path` at the ref, so commits elsewhere in the repository do not count |
| Verdict | `current` is compared with the accepted `revision` for equality |
| `change_url` | A compare link from the accepted to the current commit, when both exist and differ. It spans the whole repository, not only `path` |
| `--change-details` | Lists commits on `path` newer than the pin, up to `--max-change-commits` (default 5); with no pin, the newest ones up to the cap |

## Web pages

Every host but `github.com`, under either key, is probed with `HEAD`, falling back to `GET` on 405/501, following redirects.

| Answer | Status | Reason |
| --- | --- | --- |
| 401, 403, 429 or any 5xx | `fetch_failed` | `http_<code>` |
| any other status ≥ 400 | `source_missing` | `http_<code>` |
| network error or unusable URL | `fetch_failed` | `request failed: …` |
| no `Last-Modified` header, or an unparsable one | `not_trackable` | `no_last_modified_header`, `unparsable_last_modified` |
| `Last-Modified` present | compared with the pin | the current revision is the header as UTC, `2026-01-02T03:04:05Z`; `change_url` is the page |

A page that refuses scripted clients is `fetch_failed`, which says nothing about whether it moved. Many vendor docs sites send no `Last-Modified`, so for them `not_trackable` says nothing either; some stamp it at deploy time, so they flag changes that are not there.

## Statuses

| Status | Meaning | Reason | Recommendation |
| --- | --- | --- | --- |
| `up_to_date` | the accepted revision is current | `accepted_revision_is_current`, `url_names_a_commit` | `none` |
| `update_available` | it is not | `accepted_revision_is_not_current` | `review_and_merge_from_upstream` (`adaptedFrom`), `assess_all_normative_content` (`authoritativeSpec`) |
| `unpinned` | readable, no revision accepted yet | `no_accepted_revision` | the same, prefixed `bootstrap_` |
| `source_missing` | the GitHub path is gone, or the page says so | `upstream_path_no_longer_exists`, `http_<code>` | `repoint_or_drop_provenance` |
| `fetch_failed` | the source could not be read | the API error, `no_published_release`, `http_<code>`, `request failed: …` | `check_source_url` |
| `not_trackable` | type `unknown` | `type_has_no_provider` | `none_source_has_no_revision_history` |
| `not_trackable` | the page reports no revision | `no_last_modified_header`, `unparsable_last_modified` | `none_source_reports_no_date` |
| `not_trackable` | broken declaration | `invalid_declaration: <problems>` | `fix_provenance_declaration` |

`took` is carried into the row and nothing else, so it cannot narrow a recommendation. The summary counts each status, `fetch_failed` as `failed`, and the rows with a warning as `warnings`.

A `warning` does not change the status or the recommendation, so read it on an `up_to_date` row too (the text report marks it `WARNING:`). On `not_found`, or an API error saying the repository or commit does not exist, repoint or drop the citation; after a refusal or network error, run the audit again with a token before judging the link.

## Rows

| Field | Holds |
| --- | --- |
| `type` | `git`, `web`, `unknown`, or the unrecognised type as declared |
| `accepted` | the pin as `{"revision": …, "attachmentVersions": {…}}`, or `null` |
| `current` | the same shape for what upstream has now, or `null` when it was not read. `current.revision` is what `llmctl-accept-source --revision` takes after a review |
| `change_url` | where to see the difference, or empty |
| `commits` | with `--change-details`: `sha`, `shortSha`, `date`, `author`, `message`, `url`; a listing that failed adds `{"error": …}` and keeps the verdict |
| `warning` | why a source fixed at a commit [did not answer](#statuses), or empty |

An unauthenticated run hits GitHub's rate limit quickly, and the result looks like `fetch_failed` rows on URLs that are fine. The report prints `Auth: unauthenticated` and a tip when that is the case.

## Recording a review

`llmctl-accept-source --repo . --file <file> [--file <file>] --url <url> --revision <revision>` ([accept_source.py](../../../../src/llmctl/accept_source.py)) writes the pin into the working tree, offline, and commits nothing. A bare URL becomes an object entry.

It refuses, writing none of the files, when any of them is outside `--repo`, does not declare the URL or declares it twice, when the revision breaks the provider's format, when the provenance is malformed, or when the entry cannot be edited in place (flow style, YAML alias or merge key). If writing a file fails, the files already written are restored, and any that cannot be is named. Recorded `attachmentVersions` are kept.
