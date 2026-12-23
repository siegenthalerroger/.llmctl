# Provenance Metadata

**Contents:** [Keys](#keys) · [Forms](#forms) · [`fidelity` and `license`](#fidelity-and-license) · [`took`](#took) · [`tracking`](#tracking) · [Declaring and reading](#declaring-and-reading) · [Other rules](#other-rules)

One convention for every file type this guide covers: skills, agents, instructions, prompts, and the reference pages a skill ships. Provenance lives under `metadata.provenance` in the file's frontmatter and nowhere else, as a mapping that holds `adaptedFrom`, `authoritativeSpec` or both, and no other key. A block placed or spelt any other way is not read as provenance, and this repository's `licences` gate rejects it. What a skill adds for its bundled files (reference pages, scripts, assets) is in [skill-structure.md](./skill-structure.md#provenance-on-bundled-files).

**A deliberate divergence from the Agent Skills spec.** The [spec](https://github.com/agentskills/agentskills/blob/main/docs/specification.mdx) types `metadata` as a map from string keys to string values; `metadata.provenance` nests lists and objects inside it. That is chosen, not overlooked: provenance has to travel inside the file it describes, and `metadata` is the one key every harness passes through without reading. A validator that enforces the spec's value type would reject these files. The harnesses the bundles target load them: Claude Code 2.1.346 and Pi 1.10.0 both listed the travel skills, whose `SKILL.md` files carry the block, on 2026-12-14.

## Keys

Two keys with different jobs:

| Key | Holds | Why it is listed |
| --- | --- | --- |
| `authoritativeSpec` | **Binding normative sources** governing the file's declared subject: format specifications, technical contracts (APIs, protocols, schemas, algorithms), operational requirements and organizational standards | The file has to conform to it, whether or not any text was copied |
| `adaptedFrom` | **Ordinary adaptations and borrowed material**: sources the work learned from, restructured or reproduced, that do not bind it | The file was shaped by it, and nothing obliges the file to follow it |

**Authority and copying are separate questions.** The key answers the first. The object-form fields `license`, `fidelity` and `took` answer the second, under either key. A binding source whose material was reproduced stays in `authoritativeSpec` as an object entry; do not also list it under `adaptedFrom` because it was copied. Within one file, a source appears under one key.

## Forms

```yaml
metadata:
  provenance:
    authoritativeSpec:
      - "https://example.com/format-spec"                   # binding; nothing reproduced
      - url: "https://github.com/example-upstream/spec/blob/main/format.md"
        license: Apache-2.0        # SPDX id of the upstream, or NONE
        fidelity: partly-derived   # how much of it landed here
        took: "The field table and the ordering rule."
    adaptedFrom:
      - url: "https://github.com/example-upstream/skills/tree/main/excel-processing"
        license: MIT
        fidelity: partly-derived
        took: "The column-mapping rules."
```

Both keys accept the same three forms, which may be mixed in one array: a URL string, an array of URL strings, or an array of objects carrying `url` plus any of `license`, `fidelity`, `took` and [`tracking`](#tracking). An object carries no other field: a misspelling such as `licence` is rejected, not read as `license`. A bare `adaptedFrom` URL means the **whole file** derives from that upstream. A bare `authoritativeSpec` URL means **cited and conformed to, nothing reproduced**, which carries no obligation. Prefer the object form wherever anything was reproduced or adapted.

## `fidelity` and `license`

**`fidelity`** is the obligation level. Absent means `largely-derived` under `adaptedFrom` (whole-file derivation) and `inspiration-only` under `authoritativeSpec` (cited, nothing reproduced). Under `authoritativeSpec`, any `took` requires an explicit `fidelity`, even one that holds only the comparison-base note described under [`took`](#took): state `inspiration-only` when nothing was reproduced. `took` records a borrowing that the default denies, and this repository's `licences` gate does not guess a fidelity from its prose.

| Value | Meaning | Upstream terms attach? |
| --- | --- | --- |
| `inspiration-only` | A concept or framing was reused; effectively no text | no |
| `structural-echo` | Section skeleton or headings, not content | no |
| `partly-derived` | Some sections genuinely derive from upstream | **yes** |
| `largely-derived` | Most of the local file derives from upstream, up to near-verbatim | **yes** |

**`license`** is the SPDX id of the **upstream**, not of this file. It is required whenever `fidelity` implies an obligation, because it decides what this file may be licensed under: this repository's `licences` gate (`llmctl-check-licenses`, `src/llmctl/check_licenses.py`) rejects a file whose own licence cannot satisfy it. Three values grant no rights at all, and the gate treats them alike: such an upstream is only safe at a fidelity that attaches no terms (`inspiration-only` or `structural-echo`), and the fix for anything more is rewriting rather than attribution.

| Value | For |
| --- | --- |
| `NONE` | A source that states no licence: a repository with no LICENSE file, a book, a blog post |
| `Proprietary` | A vendor documentation site whose terms reserve all rights |
| `NOASSERTION` | An upstream whose licence has not been established yet |

Where terms attach, the upstream also needs a row in `dependency-licenses.yml` with its copyright `holder`: the generated notices take the copyright line from there, and the `pack` gate fails without it.

A file whose upstream obligation cannot be met by the repository default licence declares its own with a top-level `license:` field, whatever its type; see [LICENSE](https://github.com/siegenthalerroger/.llmctl/blob/main/LICENSE). The file's own licence is that top-level field, spelt exactly `license`; no other spelling or place is read.

## `took`

`took` is optional, and it records **borrowing**: what was actually taken from this upstream, nothing else. Under `authoritativeSpec` it requires an explicit `fidelity` ([above](#fidelity-and-license)).

- **Single line.**
- **Specific enough to identify the reused material.** Name the rules, tables, sections, procedures or concepts: "The severity tiers and the location / why-it-matters / how-to-fix evidence standard." A vague label such as "the general approach", "the framing" or "the structure" names nothing a reader could find in both files, so it cannot close a drift review.
- **Never an exclusion list** ("not taken", "original locally"). That is an open set: upstream can add sections indefinitely, so it is wrong the moment upstream grows, and no local change ever triggers a refresh.
- **Never a measurement** (line-overlap percentages, sizes, counts). Both sides move; `fidelity` carries the same signal durably. Put a measurement in the commit message that motivated it.
- **Omit it when the whole upstream file was carried over into the declaring file.** A list there misreads a copy as a selective adaptation. A script or asset attributed in its owning `SKILL.md` is the exception: its `took` always names the companion's path, even for a whole-file copy ([skill-structure.md](./skill-structure.md#provenance-on-bundled-files)).
- **Do not overload it.** The licence goes in `license`, the obligation level in `fidelity`, follow-up work in the tracker. The one exception: a short note on why the URL is *not* a line-for-line comparison base (upstream moved or restructured the path), because it changes how the next reviewer reads the diff.
- **Test:** could a reader find each named item in the local file and in the upstream? If not, it is too vague to record.

**`took` is not an update allowlist.** Whether a change needs integrating is decided by what the source is:

| Source | Role of `took` in a drift review |
| --- | --- |
| **Binding** (`authoritativeSpec`) | None. Every changed or newly introduced normative content relevant to the declared subject is assessed, whether or not `took` mentions it. `took` never excludes a new binding requirement |
| **Nonbinding selective adaptation** (`adaptedFrom` with a specific `took`) | The reviewer reads the upstream change and may decide that a change outside the declared borrowing needs no integration. That is a judgement, recorded in the review; it is not an automatic closure |
| **`took` missing or vague** | None. Review the whole change. A missing or vague `took` never justifies dismissing a change |

Deciding that a change needs no integration is still a review of it, so its revision is recorded ([when a pin may move](#when-a-pin-may-move)).

**Normative content** is what states what the subject must, must not or may do: requirements, constraints, limits, schemas, defaults, deprecations, new mandatory behaviour. Explanation, examples and rationale are not. **The declared subject** is what the declaring file says it governs: a primitive's `description`, or a reference page's title and scope. A change that is irrelevant to the declared subject needs no integration; that conclusion comes from the subject, never from `took`.

## `tracking`

`tracking` records the upstream revision last reviewed, so an edit to the local file alone never changes what counts as drift.

```yaml
    adaptedFrom:
      - url: "https://github.com/OWNER/REPO/blob/main/docs/guide.md"
        license: MIT
        fidelity: partly-derived
        took: "The review checklist."
        tracking:
          revision: "0123456789abcdef0123456789abcdef01234567"   # illustrative
```

| Field | Rule |
| --- | --- |
| `type` | How the source is read: `git`, `web` or `unknown`. Omit it where the URL decides: `github.com` is `git`, any other host `web`. A `github.com` URL can be declared `unknown` only when it is not a repository, `tree` or `blob` URL (an issue, release, wiki or discussion page), and nothing else but `git` |
| `track` | `releases` only, and only for `git`: compare against the latest release instead of the ref in the URL |
| `revision` | A non-empty string, always quoted, whose format belongs to the type. `git`: 40 lowercase hex digits, the newest commit touching the declared path. `web`: none |
| `attachmentVersions` | A mapping of attachment IDs to positive integers, written as JSON on one line, for a source that versions attachments separately. `git` and `web` sources take none |

- `tracking` is a non-empty mapping on an object entry. Without it, or without a `revision` in it, no reviewed revision is recorded.
- Tracking fields go inside `tracking` and attribution fields beside `url`. A field in the wrong one, or an unknown field, is an error.
- No part of an entry is shared through a YAML anchor and alias, merge keys included: recording a revision would change both places.
- **One declaration per URL in a file.** A pin needs one entry to land on; merge duplicates and keep every `took`.
- Write it as above: a block mapping, `revision` in double quotes, `attachmentVersions` as JSON on one line. Line-based readers may depend on that layout.
- **`type: unknown`** is for a source nothing can read, such as a book record. It stays listed and takes no pin:

  ```yaml
  - url: "https://openlibrary.org/isbn/{isbn}"
    tracking:
      type: unknown
  ```

- A `web` source takes no pin for now: the modification date a site sends tells when the page was deployed or cached, not when its content changed, so the page would read as changed after every deploy. The drift audit still reports a page that is gone; whether its content changed has to be checked by reading it.
- A GitHub URL that names a full commit SHA needs no pin: it already fixes its revision.

### When a pin may move

A pin states that someone read the upstream up to that revision, so it moves only after that review.

| Situation | What to record |
| --- | --- |
| The review changed the local file | The revision reviewed, with the edit |
| The review found nothing to change | The revision reviewed: unrecorded, the same change is flagged again |
| No pin yet | The revision whose content was read in full |
| Upstream moved again after the review | Still the revision reviewed, never "latest" |
| Several files cite the URL | Each file for its own subject, once that subject has been reviewed |

This repository's tooling writes a pin with `llmctl-accept-source`; the `meta-update-repo` skill (source repository only) gives the procedure.

## Declaring and reading

- **Copying is declared per file, by the file that contains the copy.** A file's provenance never covers another file's: a skill's `SKILL.md` does not stand in for its reference pages. The licence check, the generated notices and the packed bundle each read a file's own declaration only, and a file with no frontmatter is taken to carry no upstream obligation. A prompt, an instruction or an agent that adapts upstream material declares it in its own frontmatter, with a top-level `license:` where the upstream's terms need one.
- **Keep the entry current.** An edit that adds, removes or rewrites borrowed material updates the entry in the same commit: `took`, `fidelity` (and with it whether `license` is required), or the entry itself once nothing borrowed is left. An upstream relicensing affects this file only if it takes content published under the new licence; what was already taken stays under the terms it was taken under.
- **Provenance is read from the source file and from the packed bundle, never from an installed copy.** `apm pack` keeps `license` and `metadata.provenance` on all four types, so the generated notices see them. `apm install` does not: on APM 0.40.3, the CLI the gates pin, it drops both from a Claude command without a warning (`--verbose` lists them), and Claude rules keep only `paths`. Keep the keys (case 2 in [frontmatter-deploy.md](./frontmatter-deploy.md)) and do not read attribution off a deployed copy.
- **Shared binding authority** for a skill, and where reference pages, scripts and assets declare theirs, are in [skill-structure.md](./skill-structure.md#provenance-on-bundled-files).

## Other rules

> **APM-first rule:** Before creating an `adaptedFrom` entry, verify the upstream content isn't available as an APM package. APM dependencies (declared in `apm.yml`) don't need provenance tracking: they're managed externally. Copy locally only where APM cannot manage the content.

**Non-repository sources** (books, papers, vendor pages) are legitimate entries:

- Cite a book by a resolver URL, not a bookshop or publisher page: `https://openlibrary.org/isbn/{isbn}`, or `https://doi.org/{doi}` where a DOI exists.
- Cite the specific edition; page-level claims do not survive an edition change.
- Give a book record [`tracking.type: unknown`](#tracking): no revision of the work can be read from it.
- Never "resolve" a `not_trackable` entry by deleting it. The update check cannot track it, but the attribution is what the entry exists to carry.

What the parser accepts and rejects, which files the drift audit reads, and how an entry can silently drop out of the audit is in the `meta-update-repo` skill (source repository only), `references/source-url-reference.md`.
