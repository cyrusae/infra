"""Serve zotero-mcp over HTTP, limited to what ACCESS allows.

zotero-mcp can serve HTTP by itself, but its settings can't switch off the tools
that change or delete things. This starts the same server with a list of tools,
and checks each call against it. The tools themselves are zotero-mcp's own.

ACCESS:
  read  look, never touch
  add   also add new things, but not change or remove what's already there
  edit  also change things and move them to Zotero's Trash
Nothing at any level deletes permanently.

SEARCH_BY_MEANING:
  off  no search index: nothing is built, and the tools that use it aren't offered
  on   build the index and keep it up to date. Heavy work, above all the first time
"""

import asyncio
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware
from starlette.responses import PlainTextResponse

# Every optional group on; the lists below decide what's really offered.
os.environ["ZOTERO_MCP_TOOLSETS"] = "all"
# No reading files off this pod into the library.
os.environ["ZOTERO_MCP_EXPOSE_LOCAL_PATHS"] = "0"

# Each tool, and the arguments Claude may send with it. ANY means all of them.
# A dict value limits an argument to the values listed.
ANY = None

READ = dict.fromkeys(
    [
        "zotero_search_items",
        "zotero_advanced_search",
        "zotero_search_by_citation_key",
        "zotero_semantic_search",
        "zotero_get_search_database_status",
        "zotero_search_collections",
        "zotero_get_recent",
        "zotero_get_tags",
        "zotero_get_collections",
        "zotero_get_collection_items",
        "zotero_get_item_metadata",
        "zotero_get_item_children",
        "zotero_get_item_fulltext",
        "zotero_get_item_related",
        "zotero_read_pdf_pages",
        "zotero_get_pdf_outline",
        "zotero_get_page_layout",
        "zotero_get_annotations",
        "zotero_get_notes",
        "zotero_synthesize_annotations",
        "zotero_export_bibliography",
        "zotero_library_coverage",
        "zotero_find_duplicates",
        "zotero_find_related_papers",
        "scite_enrich_item",
        "scite_enrich_search",
        "scite_check_retractions",
    ],
    ANY,
)

ADD = {
    "zotero_add_item": ANY,
    "zotero_attach_file": {"item_key": ANY, "url": ANY, "filename": ANY},
    "zotero_create_annotation": ANY,
    "zotero_add_item_relation": ANY,
    "zotero_manage_note": {
        "action": ["create"],
        "item_key": ANY,
        "note_text": ANY,
        "note_title": ANY,
        "tags": ANY,
    },
    "zotero_manage_collection": {
        "action": ["create"],
        "name": ANY,
        "parent_collection": ANY,
    },
    "zotero_set_item_collections": {"item_keys": ANY, "add_to": ANY},
    "zotero_batch_update": {
        "item_keys": ANY,
        "query": ANY,
        "tag": ANY,
        "add_tags": ANY,
        "limit": ANY,
    },
}

EDIT = {
    "zotero_update_item": ANY,
    "zotero_update_annotation": ANY,
    "zotero_batch_update": ANY,
    "zotero_set_item_collections": ANY,
    "zotero_set_item_parent": ANY,
    "zotero_remove_item_relation": ANY,
    # Trash, so recoverable:
    "zotero_delete_item": ANY,
    "zotero_manage_note": ANY,
    "zotero_merge_duplicates": ANY,
    # Zotero has no Trash for collections, so "delete" stays off.
    "zotero_manage_collection": {
        "action": ["create", "update"],
        "collection_key": ANY,
        "name": ANY,
        "parent_collection": ANY,
        "to_top_level": ANY,
    },
}

# These need the search index.
INDEX_TOOLS = {"zotero_semantic_search", "zotero_get_search_database_status"}

# Left out at every level:
#   zotero_delete_annotation: permanent.
#   zotero_switch_library, zotero_list_libraries, zotero_copy_items_between_libraries:
#     this serves one library.
#   zotero_update_search_database: the index updates itself.
#   zotero_get_attachment_path, zotero_authorize_local_writes,
#     zotero_write_capabilities, zotero_list_feeds, zotero_get_feed_items: need
#     the Zotero app on the same machine.
#   search, fetch: ChatGPT's connector.
LEVELS = {
    "read": {**READ},
    "add": {**READ, **ADD},
    "edit": {**READ, **ADD, **EDIT},
}


def refusal(access: str, tool: str, args: dict) -> str | None:
    """Why this call isn't allowed, or None if it is."""
    allowed = LEVELS[access]
    if tool not in allowed:
        return f"{tool} is switched off on this server (ACCESS={access})."
    rules = allowed[tool]
    if rules is ANY:
        return None
    for name, value in args.items():
        if name not in rules:
            if not value:  # an unused argument sent as null, false or empty
                continue
            return f"{tool} can't use {name!r} on this server (ACCESS={access})."
        if rules[name] is not ANY and value not in rules[name]:
            return (
                f"{tool} only allows {name}={' or '.join(rules[name])} "
                f"on this server (ACCESS={access})."
            )
    return None


def url_refusal(url: str, hosts: list[str]) -> str | None:
    """Only fetch from sites that host papers.

    Fetching an address tells its owner whatever is in the address, so a hostile
    paper could ask for one that spells out your notes.
    """
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
    except ValueError:
        host = ""
    clean = host and "\\" not in url and "@" not in parts.netloc
    if clean and any(host == h or host.endswith("." + h) for h in hosts):
        return None
    return (
        f"This server only fetches from paper sites, and {host or 'that address'} "
        "isn't on its list (PAPER_HOSTS). Add the paper by DOI, arXiv ID, ISBN or "
        "BibTeX instead."
    )


def check_urls(tool: str, args: dict, hosts: list[str]) -> str | None:
    if tool == "zotero_attach_file":
        return url_refusal(str(args.get("url") or ""), hosts)
    if tool != "zotero_add_item":
        return None
    source = args.get("source")
    if not isinstance(source, str):
        args["source"] = source = json.dumps(source)
    kind = args.get("source_type") or "auto"
    # Pasted BibTeX and CSL JSON are read, not fetched, so an address inside is
    # fine. Say which it is, so zotero-mcp can't take it for something else.
    if kind in ("auto", "bibtex") and source.lstrip().startswith("@"):
        args["source_type"] = "bibtex"
        return None
    if kind in ("auto", "csl_json") and source.lstrip().startswith(("{", "[")):
        args["source_type"] = "csl_json"
        return None
    if kind == "url" or "://" in source:
        for url in filter(None, re.split(r"[\s,]+", source)):
            if "://" in url or kind == "url":
                if problem := url_refusal(url, hosts):
                    return problem
    return None


# What goes in the log for each write: which items, never the text.
LOGGED = {
    "action", "item_key", "item_keys", "collection_key", "attachment_key",
    "annotation_key", "keeper_key", "duplicate_keys", "related_item_key",
    "parent_key", "source_type", "url", "add_tags", "remove_tags", "tags",
    "add_to", "remove_from", "query", "tag", "confirm", "auto",
}  # fmt: skip


class Guard(Middleware):
    def __init__(self, access: str, hosts: list[str]):
        self.access, self.hosts = access, hosts

    async def on_call_tool(self, context, call_next):
        tool = context.message.name
        args = context.message.arguments = dict(context.message.arguments or {})
        problem = refusal(self.access, tool, args)
        if not problem and tool not in READ:
            problem = check_urls(tool, args, self.hosts)
        if tool not in READ:
            shown = {k: v for k, v in args.items() if k in LOGGED and v is not None}
            verdict = "refused" if problem else "allowed"
            print(f"write {verdict}: {tool} {json.dumps(shown)[:500]}", flush=True)
        if problem:
            raise ToolError(problem)
        return await call_next(context)


def write_search_config(path: Path, index: bool) -> None:
    """Search settings. zotero-mcp keeps its place in the same file, so merge.

    Without an index there must be no file. zotero-mcp takes it as a sign that
    there is one: ordinary search falls back to it when it finds nothing, which
    loads the model. The file outlives the pod, so remove an old one.
    """
    if not index:
        path.unlink(missing_ok=True)
        return
    try:
        config = json.loads(path.read_text())
    except (OSError, ValueError):
        config = {}
    search = config.setdefault("semantic_search", {})
    search["embedding_model"] = "default"  # small, runs here, no API key
    search["include_fulltext"] = True
    search["chunking"] = {"enabled": True, "max_chunks_per_item": 100}
    search["idle_unload_minutes"] = 10
    # "startup" also means: before a search, look for changes in the background.
    search.setdefault("update_config", {}).update(
        auto_update=True, update_frequency="startup"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2))


def main() -> None:
    access = os.environ.get("ACCESS", "read")
    if access not in LEVELS:
        raise SystemExit(f"ACCESS must be one of {', '.join(LEVELS)}, not {access!r}")
    # Quoted in the YAML: a bare off or on would arrive as "false" or "true".
    by_meaning = os.environ.get("SEARCH_BY_MEANING", "off")
    if by_meaning not in ("off", "on"):
        raise SystemExit(f"SEARCH_BY_MEANING must be off or on, not {by_meaning!r}")
    index = by_meaning == "on"
    if not index:
        for tool in INDEX_TOOLS:
            for level in LEVELS.values():
                level.pop(tool, None)
    hosts = os.environ["PAPER_HOSTS"].lower().split()
    write_search_config(Path.home() / ".config/zotero-mcp/config.json", index)

    from zotero_mcp._http_auth import configure_http_auth
    from zotero_mcp.server import mcp

    # Every request needs "Authorization: Bearer $ZOTERO_MCP_AUTH_TOKEN".
    # Without that variable this refuses to start.
    configure_http_auth(mcp, "0.0.0.0")
    known = {tool.name for tool in asyncio.run(mcp.list_tools())}
    mcp.enable(names=set(LEVELS[access]), components={"tool"}, only=True)
    mcp.add_middleware(Guard(access, hosts))

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(_request):
        return PlainTextResponse("ok")

    print(
        f"ACCESS={access} SEARCH_BY_MEANING={by_meaning}: {len(LEVELS[access])} tools",
        flush=True,
    )
    if gone := set(LEVELS[access]) - known:
        print(f"listed here but not in this zotero-mcp: {sorted(gone)}", flush=True)
    mcp.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=8000,
        # Nothing kept between requests, so a restart doesn't strand a client.
        stateless_http=True,
        # Answer to one hostname, and to no browser page.
        host_origin_protection=True,
        allowed_hosts=[os.environ["PUBLIC_HOST"]],
        allowed_origins=[],
    )


if __name__ == "__main__":
    main()
