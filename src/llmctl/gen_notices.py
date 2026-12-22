"""Generate THIRD-PARTY-NOTICES.md for the marketplace repo.

Three inputs per bundle: the vendored APM dependencies its embedded apm.lock.yaml
records, the per-file licence exceptions inside it, and every remaining provenance
source. Obligation and credit are kept apart -- sources whose terms attach go under
Notices, the rest under Acknowledgements, because listing an `inspiration-only`
source as a notice would imply a condition that does not exist.

pack_marketplace.py imports `write()`; the `pack` gate fails on any `UNRECORDED`
upstream: a vendored dependency with no licence, or an adapted file whose upstream
has no recorded copyright holder. See CONTRIBUTING.md#licensing.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import typer
from ruamel.yaml import YAML

from . import cli_options, pins
from . import github as githublib
from . import provenance as prov
from .bundle import PLUGINS_DIR, bundle_identity
from .cli_options import Log

UNRECORDED = "UNRECORDED"


# --- Readers ---------------------------------------------------------------


def read_license_map(path: Path) -> dict:
    """dependency-licenses.yml as {source key: {spdx, holder, license_url, ...}}.

    A missing file is an empty map, not an error: a workspace with no vendored
    upstreams has nothing to record, and every consumer already handles an
    unrecorded dependency by reporting it.
    """
    path = Path(path)
    if not path.is_file():
        return {}
    with Path(path).open(encoding="utf-8") as handle:
        data = YAML(typ="safe").load(handle) or {}
    entries = {}
    for key, raw in data.items():
        info = dict(raw or {})
        for field in ("notice", "note"):
            if isinstance(info.get(field), str):
                info[field] = info[field].strip()
        entries[str(key)] = info
    return entries


def read_lock_dependencies(bundle_dir: str | Path) -> list[dict]:
    """Every dependency recorded in a packed bundle's apm.lock.yaml."""
    lock = pins.read_lock(Path(bundle_dir) / "apm.lock.yaml")
    return [dict(d) for d in (lock or {}).get("dependencies") or [] if d.get("repo_url")]


# Hosts whose path *is* the identity rather than a section of a site. An ISBN or
# DOI resolver names one work, so three books behind openlibrary.org are three
# sources and must not collapse into a single row crediting the resolver.
IDENTIFIER_HOSTS = ("openlibrary.org", "doi.org", "dx.doi.org", "search.worldcat.org")


def slug(repo_url: str) -> str:
    """Identity of a source, as used to key dependency-licenses.yml.

    A GitHub URL collapses to `github.com/owner/repo`, which is what the map is
    keyed by. Anything else keeps its own host -- a documentation site is a real
    source, and rewriting `helm.sh/docs` into a github.com path would invent a
    repository that does not exist. Identifier resolvers are the exception: the
    host alone names a catalogue, not a source.
    """
    bare = re.sub(r"^https?://", "", repo_url).rstrip("/")
    bare = re.sub(r"\.git$", "", bare)
    parts = bare.split("/")
    if parts[0] == "github.com":
        return "/".join(parts[:3])
    if "." not in parts[0]:  # a bare `owner/repo` from a lockfile
        return "/".join(["github.com", *parts[:2]])
    if parts[0] in IDENTIFIER_HOSTS:
        return bare  # host + identifier, one key per work
    return parts[0]  # a documentation host


def canonical(key: str, licenses: dict) -> str:
    """Resolve a slug to the licence map's own key, ignoring case.

    GitHub owner and repo names are case-insensitive, and the two inputs
    disagree about casing: APM's lockfile lowercases `repo_url` (keeping the
    original in `materialization_repo_url`, which not every entry carries),
    while `metadata.provenance` records the upstream URL as written. Without
    folding, one repository arrives under two keys -- the provenance row finds
    its licence and the lockfile row ships `UNRECORDED` beside it, for a
    dependency whose terms are in fact on file. Folding here rather than
    lowercasing the map keeps the upstream's real casing in the output.
    """
    if key in licenses:
        return key
    folded = key.lower()
    for candidate in licenses:
        if candidate.lower() == folded:
            return candidate
    return key


def link(key: str, url: str | None = None) -> str:
    """Markdown link for a source key, pointing at something that resolves."""
    if key.startswith("github.com/"):
        return "[{}](https://{})".format(key[len("github.com/") :], key)
    return "[{}]({})".format(key, url or "https://" + key)


def upstream_path(url: str) -> str:
    """The upstream file a provenance entry points at, for disambiguation."""
    m = re.match(r"https?://github\.com/[^/]+/[^/]+/(?:blob|tree)/[^/]+/(.+)$", url)
    return m.group(1) if m else ""


# --- Gathering -------------------------------------------------------------


class BundleFile(NamedTuple):
    """One file inside a packed bundle, named as the bundle sees it."""

    rel: str
    record: prov.Record


def bundle_provenance(bundle_dir: str) -> list[BundleFile]:
    """Provenance carried by the files inside a packed bundle."""
    found = []
    for sub in ("agents", "skills", "instructions", "commands"):
        top = Path(bundle_dir) / sub
        if not top.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames.sort()
            for name in sorted(filenames):
                if not prov.is_content(name):
                    continue
                path = str(Path(dirpath) / name)
                record = prov.parse(path)
                if record.entries or record.declared:
                    rel = os.path.relpath(path, bundle_dir).replace("\\", "/")
                    found.append(BundleFile(rel, record))
    return found


def collect(marketplace: str | Path) -> list[dict]:
    plugins = Path(marketplace) / PLUGINS_DIR
    if not plugins.is_dir():
        return []
    bundles = []
    for child in sorted(plugins.iterdir()):
        path = str(child)
        if child.is_dir():
            name, version = bundle_identity(child)
            # The notices keep the `name-version` heading they have always had, so the
            # file reads the same from one release to the next.
            bundles.append(
                {
                    "release": f"{name}-{version}",
                    "dir": path,
                    "deps": read_lock_dependencies(path),
                    "files": bundle_provenance(path),
                }
            )
    return bundles


# --- Rendering -------------------------------------------------------------


# What a bundle's own section reports: the upstream it vendors whole, and the
# files it adapted. `Writer` is `out.append` -- every section appends lines to
# the one document being built.
Writer = Callable[[str], None]

Notice = tuple[str, str, str, str, str]
Exception_ = tuple[str, str, str, str, str, str, str, str]


def preamble(w: Writer) -> None:
    """What the document is, and what each of its two lists means."""
    w("# Third-party notices")
    w("")
    w("<!-- Generated by llmctl-gen-notices in .llmctl. Do not edit by hand;")
    w("     re-run it (or a release) instead. -->")
    w("")
    w(
        "Plugin bundles here vendor skills authored elsewhere, and adapt content from "
        "upstream sources. `apm pack` copies skill files only — it does not carry "
        "upstream `LICENSE` text — so the obligations are collected here and the "
        "licence texts ship in each bundle's `LICENSES/` directory."
    )
    w("")
    w(
        "**Notices** lists sources whose terms attach to what we redistribute. "
        "**Acknowledgements** credits sources that shaped this work without imposing "
        "a condition — being listed there is not a licence claim."
    )
    w("")
    w(
        "Each bundle's `apm.lock.yaml` records the upstream `repo_url`, the resolved "
        "commit, and a SHA-256 per file, and is the authoritative record of what that "
        "bundle actually contains."
    )
    w("")


def bundle_rows(
    bundle: dict, licenses: dict, ack: dict[str, tuple[set[str], str]]
) -> tuple[list[Notice], list[Exception_]]:
    """One bundle's obligations, split by where they come from.

    Anything the bundle carries without an obligation lands in `ack` instead:
    it is credited once across the whole document, not once per bundle.
    """
    notices: list[Notice] = []
    exceptions: list[Exception_] = []

    for dep in bundle["deps"]:
        key = canonical(slug(dep["repo_url"]), licenses)
        info = licenses.get(key)
        if not info:
            notices.append((dep.get("name", key), key, UNRECORDED, "", ""))
            continue
        notices.append(
            (
                dep.get("name", key),
                key,
                info.get("spdx", "?"),
                info.get("holder", ""),
                str(dep.get("resolved_commit", ""))[:12],
            )
        )

    for rel, record in bundle["files"]:
        for entry in record.entries:
            fidelity = prov.effective_fidelity(entry)
            key = canonical(slug(entry.url), licenses)
            if not prov.OBLIGATION.get(fidelity, True):
                ack.setdefault(key, (set(), entry.url))[0].add(fidelity)
                continue
            info = licenses.get(key, {})
            # The copyright line is the one thing these licences oblige us to
            # carry, and only the map records it. Without a row the notice would
            # ship with no holder; the marker makes the `pack` gate fail instead.
            exceptions.append(
                (
                    rel,
                    record.effective,
                    entry.license or info.get("spdx", "?"),
                    fidelity,
                    key,
                    info.get("holder") or UNRECORDED,
                    upstream_path(entry.url),
                    entry.url,
                )
            )

    return notices, exceptions


def bundle_section(
    w: Writer, name: str, notices: list[Notice], exceptions: list[Exception_]
) -> None:
    """One `## <bundle>` heading and the two tables under it."""
    w(f"## {name}")
    w("")
    if notices:
        w("### Vendored dependencies")
        w("")
        w("| Skill | Upstream | Licence | Copyright | Commit |")
        w("| --- | --- | --- | --- | --- |")
        for dep_name, key, spdx, holder, commit in sorted(notices):
            w(f"| `{dep_name}` | {link(key)} | {spdx} | {holder or '—'} | `{commit or '—'}` |")
        w("")
    if not exceptions:
        return
    w("### Adapted content")
    w("")
    w("| File | Licensed as | Upstream | Upstream licence | Copyright |")
    w("| --- | --- | --- | --- | --- |")
    for rel, effective, spdx, fidelity, key, holder, path, url in sorted(exceptions):
        source = f"{link(key)} — [`{path}`]({url})" if path else link(key, url)
        w(f"| `{rel}` | {effective} | {source} | {spdx} ({fidelity}) | {holder or '—'} |")
    w("")
    w(
        "Each file above is a **modification** of its upstream. Where the "
        "upstream is Apache-2.0 or CC-BY-SA-4.0, this line is the statement of "
        "changes those licences require."
    )
    w("")


def notice_files_section(w: Writer, bundles: list[dict], licenses: dict) -> None:
    """NOTICE files must be reproduced verbatim (Apache-2.0 section 4d)."""
    carried = {canonical(slug(d["repo_url"]), licenses) for b in bundles for d in b["deps"]}
    texts = [
        (k, licenses[k]["notice"]) for k in sorted(carried) if licenses.get(k, {}).get("notice")
    ]
    if not texts:
        return
    w("## NOTICE files")
    w("")
    w("Apache-2.0 section 4(d) requires these to travel with any redistribution.")
    w("")
    for key, text in texts:
        w("**{}**".format(key.replace("github.com/", "")))
        w("")
        w("```text")
        for line in text.split("\n"):
            w(line)
        w("```")
        w("")


def acknowledgements_section(
    w: Writer, ack: dict[str, tuple[set[str], str]], licenses: dict
) -> None:
    """Credit for what shaped the work without imposing a condition."""
    if not ack:
        return
    w("## Acknowledgements")
    w("")
    w(
        "Sources that shaped this work without imposing a condition — an idea, a "
        "structure, or a specification cited but not reproduced. Listed as credit, "
        "not as a licence claim."
    )
    w("")
    w("| Source | Attribution | Licence | How it was used |")
    w("| --- | --- | --- | --- |")
    for key in sorted(ack):
        fidelities, url = ack[key]
        info = licenses.get(key, {})
        spdx = info.get("spdx")
        licence = "no licence" if spdx == "NONE" else (spdx or "not recorded")
        # Attribution carries the identity, which for a source keyed by an
        # ISBN or DOI is the only human-readable thing in the row.
        used = ", ".join(sorted(fidelities))
        w(f"| {link(key, url)} | {info.get('holder', '') or '—'} | {licence} | {used} |")
    w("")


def licence_texts_section(w: Writer) -> None:
    """Where the full texts live, and what each licence asks for."""
    w("## Licence texts")
    w("")
    w(
        "Full texts ship in each bundle's `LICENSES/` directory and at the repository "
        "root. MIT requires its copyright and permission notice to accompany "
        "redistribution; Apache-2.0 additionally requires the licence, any NOTICE "
        "file, and a statement of changes; CC-BY-SA-4.0 requires attribution, a "
        "change indication, and that adaptations carry the same licence."
    )
    w("")


def render(bundles: list[dict], licenses: dict) -> str:
    """The whole notices document, section by section, in reading order."""
    out: list[str] = []
    w = out.append
    preamble(w)

    ack: dict[str, tuple[set[str], str]] = {}  # slug -> (reasons, url), across all bundles
    for bundle in bundles:
        notices, exceptions = bundle_rows(bundle, licenses, ack)
        if notices or exceptions:
            bundle_section(w, bundle["release"], notices, exceptions)

    notice_files_section(w, bundles, licenses)
    acknowledgements_section(w, ack, licenses)
    licence_texts_section(w)
    return "\n".join(out)


def render_for(ws: str | Path, marketplace: str | Path) -> str:
    """The notices text for `marketplace`, from `ws`'s licence map."""
    licenses = read_license_map(Path(ws) / "dependency-licenses.yml")
    bundles = collect(marketplace)
    if not bundles:
        raise RuntimeError(f"no packed bundles under {marketplace}/plugins")
    return render(bundles, licenses)


def write(ws: str | Path, marketplace: str | Path) -> Path:
    target = Path(marketplace) / "THIRD-PARTY-NOTICES.md"
    with Path(target).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(render_for(ws, marketplace))
    return target


def unrecorded(text: str) -> list[str]:
    """Upstream keys the notices could not find a licence or copyright holder for.

    Two row shapes carry the marker: a vendored dependency with no map row (in
    its licence column) and an adapted file whose upstream has no recorded
    holder (in its copyright column, the last).
    """
    vendored = rf"\| `[^`]*` \| \[([^\]]+)\]\([^)]*\) \| {UNRECORDED} \|"
    adapted = rf"^\| `[^`]*` \| [^|]+ \| \[([^\]]+)\]\([^|]*\| [^|]+ \| {UNRECORDED} \|$"
    return sorted(
        {m.group(1) for m in re.finditer(vendored, text)}
        | {m.group(1) for m in re.finditer(adapted, text, re.MULTILINE)}
    )


# --- Verification ----------------------------------------------------------


class Checked(NamedTuple):
    """One upstream's recorded licence against what its host reports today."""

    key: str
    recorded: str
    reported: str
    status: str


def relicensing(licenses: dict, gh: githublib.GitHub) -> list[Checked]:
    """Re-query each upstream's licence and say where the API disagrees.

    How an upstream relicence surfaces. The API is not authoritative -- it
    reports NOASSERTION for a LICENSE it cannot classify -- so `drift` means
    "re-read their LICENSE", not "the record is wrong".
    """
    rows = []
    for key, info in sorted(licenses.items()):
        recorded = info.get("spdx", "?")
        if not key.startswith("github.com/"):
            # A documentation host has no repo to query. Its terms come from the
            # site, which is exactly why the entry carries a `note`.
            rows.append(Checked(key, recorded, "", "not a repository"))
            continue
        owner, _, repo = key[len("github.com/") :].partition("/")
        try:
            reported = gh.repo_license(owner, repo)
        except githublib.ApiError as exc:
            rows.append(Checked(key, recorded, "", f"could not query ({exc})"))
            continue
        if reported == recorded:
            rows.append(Checked(key, recorded, reported, "ok"))
        elif reported == "NOASSERTION":
            rows.append(Checked(key, recorded, reported, "ok (API cannot classify it; see note)"))
        else:
            rows.append(Checked(key, recorded, reported, "drift"))
    return rows


def verify(licenses: dict, gh: githublib.GitHub, log: Log = print) -> int:
    """Print every upstream's licence check; exit code counts the drift."""
    rows = relicensing(licenses, gh)
    for row in rows:
        log(f"  {row.key:<44} {row.recorded:<14} {row.status}")
    drift = [row for row in rows if row.status == "drift"]
    if drift:
        log(
            f"\n{len(drift)} upstream(s) may have relicensed. Re-read their LICENSE "
            f"file and update dependency-licenses.yml."
        )
    return 1 if drift else 0


def main(
    repo: Path = cli_options.REPO_OPTION,
    marketplace: Path = cli_options.MARKETPLACE_OPTION,
    check: bool = typer.Option(
        False,
        "--check",
        help="Regenerate to memory and diff against the file on "
        "disk; write nothing, exit 1 when stale.",
    ),
    verify_: bool = typer.Option(
        False,
        "--verify",
        help="Re-query each upstream's licence via the GitHub API "
        "and warn on drift from dependency-licenses.yml.",
    ),
    github_token: str = typer.Option(
        "", "--github-token", help="Overrides GITHUB_TOKEN / GH_TOKEN."
    ),
) -> None:
    """Regenerate the marketplace's third-party notices from what each bundle carries."""
    ws, marketplace = repo.resolve(), marketplace.resolve()
    if verify_:
        licenses = read_license_map(ws / "dependency-licenses.yml")
        print(f"verifying {len(licenses)} recorded upstream licence(s):")
        raise typer.Exit(verify(licenses, githublib.GitHub(githublib.token(github_token))))

    try:
        text = render_for(ws, marketplace)
    except RuntimeError as exc:
        sys.stderr.write(f"{exc} - run pack_marketplace.py first\n")
        raise typer.Exit(1) from None
    target = marketplace / "THIRD-PARTY-NOTICES.md"

    if check:
        existing = target.read_text(encoding="utf-8") if target.is_file() else ""
        if existing.replace("\r\n", "\n") != text:
            sys.stderr.write("THIRD-PARTY-NOTICES.md is out of date - run `apm run gen-notices`\n")
            raise typer.Exit(1)
        print("THIRD-PARTY-NOTICES.md is current")
        return

    with Path(target).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    missing = unrecorded(text)
    if missing:
        sys.stderr.write(
            "no licence or copyright holder recorded for: {} - add them to "
            "dependency-licenses.yml\n".format(", ".join(missing))
        )
    print(f"[notices] {target} ({len(collect(marketplace))} bundle(s))")


def cli() -> None:
    typer.run(main)
