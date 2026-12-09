from core.operate import linked

LISTING = """Checking MCP server health…

claude.ai Google Drive: https://drivemcp.googleapis.com/mcp/v1 - ✔ Connected
claude.ai Craft: https://mcp.craft.do/my/mcp - ! Needs authentication
claude.ai Reclaim.ai: https://mcp.reclaim.ai - ✔ Connected
local-thing: node server.js - ✔ Connected
"""


def test_parse_list_keeps_connected_claude_ai_only():
    assert linked.parse_list(LISTING) == ["Google_Drive", "Reclaim_ai"]


def test_resolve_by_loose_name():
    names = ["Google_Drive", "Reclaim_ai"]
    assert linked.resolve("google drive", names) == "Google_Drive"
    assert linked.resolve("Drive", names) == "Google_Drive"
    assert linked.resolve("reclaim", names) == "Reclaim_ai"
    assert linked.resolve("notion", names) == ""


def test_read_tools_are_scoped():
    read = linked.tools_for("Google_Drive", False)
    assert "mcp__claude_ai_Google_Drive__search_files" in read
    assert not any(t.endswith(("trash_file", "share_file", "create_file")) for t in read)
    assert linked.tools_for("Google_Drive", True) == ("mcp__claude_ai_Google_Drive",)


def test_registered_with_operator():
    from core.operate import tools

    names = {d["name"] for d in tools.DECLARATIONS}
    assert {"linked_apps", "linked_read", "linked_change"} <= names
    assert tools.HANDLERS["linked_read"] is linked.linked_read
