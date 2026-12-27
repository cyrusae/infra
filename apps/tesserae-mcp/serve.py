"""Run Tesserae's MCP bridge over HTTP instead of stdin/stdout.

The bridge ships as a program an agent starts on its own computer. It's built on
the MCP SDK's FastMCP, which can also serve HTTP, so this only changes how it's
served: the tools and the calls to Tesserae are the bridge's own.

TESSERAE_URL and TESSERAE_MCP_TOKEN are read by the bridge itself.
"""

import os

from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import PlainTextResponse
from tesserae_mcp import build_server

# Named one by one, so a bridge upgrade can't add a tool here unnoticed.
# Left out on purpose:
#   *_native_scene, render_native_preview, native_scene_guide: they read and
#     write files next to the bridge, which here is this pod, and the X4 can't
#     use native screens anyway.
#   set_canvas_background: paid image generation (fal.ai).
TOOLS = {
    # look
    "list_widgets",
    "get_widget_options",
    "get_widget_choices",
    "probe_widget_data",
    "list_services",
    "list_icons",
    "list_fonts",
    "list_devices",
    "describe_actions",
    "list_pages",
    "get_canvas",
    "render_preview",
    "render_report",
    "measure_text",
    "arrange",
    "list_rotations",
    "list_schedules",
    "list_decks",
    "suggest_decks",
    # change
    "create_canvas_page",
    "delete_canvas_page",
    "set_canvas",
    "patch_canvas",
    "add_element",
    "add_elements_bulk",
    "update_element",
    "append_code",
    "delete_element",
    "add_font",
    "delete_font",
    "bind_devices",
    "push_to_device",
    "create_rotation",
    "delete_rotation",
    "create_schedule",
    "delete_schedule",
    "create_deck",
    "delete_deck",
    "say",
}


def main() -> None:
    server = build_server()

    offered = {tool.name for tool in server._tool_manager.list_tools()}
    for name in offered - TOOLS:
        server.remove_tool(name)
    print(f"tools on: {len(offered & TOOLS)}, off: {sorted(offered - TOOLS)}", flush=True)
    if missing := TOOLS - offered:
        print(f"listed here but not in this bridge: {sorted(missing)}", flush=True)

    server.settings.host = "0.0.0.0"
    server.settings.port = 8000
    # No session kept between requests, so a pod restart doesn't strand a client.
    server.settings.stateless_http = True
    # Host check against DNS rebinding. The SDK's default only allows localhost.
    server.settings.transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[os.environ["PUBLIC_HOST"]],
        allowed_origins=[],
    )

    @server.custom_route("/healthz", methods=["GET"])
    async def healthz(_request):
        return PlainTextResponse("ok")

    server.run(transport="streamable-http")


if __name__ == "__main__":
    main()
