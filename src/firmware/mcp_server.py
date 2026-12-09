"""Expose the firmware entry points over a stdio MCP transport.

Every tool returns the same JSON payload as the CLI; the transport never
judges the design itself. Tools that write PNGs also return them inline
as ImageContent so a vision-capable model sees the render directly.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import cast

from jsonschema import Draft202012Validator
from mcp import types
from mcp.server import Server, ServerRequestContext
from mcp.server.lowlevel import NotificationOptions
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server

from . import __version__, _vrp, service
from .records import (
    DecisionInput,
    InsightStatusInput,
    ReadInput,
    ReconcileInput,
    SongReceiptInput,
    StageImpressionInput,
    VisionReviewInput,
)
from .workspace import reject_symlinks, workspace_path

_CONTRACT = {"contract_path": {"type": "string"}}
_OUT = {"out_dir": {"type": "string"}}
_STRINGS = {"type": "array", "items": {"type": "string"}}


def _schema(properties: Mapping[str, object], required: list[str]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": dict(properties),
        "required": required,
        "additionalProperties": False,
    }


TOOLS: dict[str, tuple[str, dict[str, object], bool]] = {
    "firmware_doctor": ("Probe the firmware toolchain", _schema({}, []), True),
    "firmware_validate": (
        "Validate a <name>.fw.json contract and resolve its MCU profile",
        _schema(_CONTRACT, ["contract_path"]),
        True,
    ),
    "firmware_check": (
        "Static gates: pin functions, netlist match, power modes, pin header",
        _schema({**_CONTRACT, **_OUT}, ["contract_path"]),
        False,
    ),
    "firmware_gates": (
        "All gates: static + build, flash/RAM budget, cppcheck, QEMU simulation",
        _schema({**_CONTRACT, **_OUT}, ["contract_path"]),
        False,
    ),
    "firmware_pins": (
        "Regenerate the contract's generated pin header",
        _schema(_CONTRACT, ["contract_path"]),
        False,
    ),
    "firmware_cues": (
        "Regenerate the bard cue header from the pinned cues.json",
        _schema(_CONTRACT, ["contract_path"]),
        False,
    ),
    "firmware_fpga_regs": (
        "Regenerate the FPGA register header from the pinned fpga-regmap.json",
        _schema(_CONTRACT, ["contract_path"]),
        False,
    ),
    "firmware_mrubyc": (
        "Regenerate the mruby/c VM config header, bytecode C sources and ruby manifest",
        _schema(_CONTRACT, ["contract_path"]),
        False,
    ),
    "firmware_power_export": (
        "Export <name>.fw-power.json (peak and average draw on the supply net) "
        "for simulation-agent PDN imports",
        _schema({**_CONTRACT, **_OUT}, ["contract_path"]),
        False,
    ),
    "firmware_ftm": (
        "Regenerate the factory test header from the pinned prodeng factory-test-spec.json",
        _schema(_CONTRACT, ["contract_path"]),
        False,
    ),
    "firmware_production_export": (
        "Export <name>.fw-production.json (gated ELF) for production-engineering-agent",
        _schema({**_CONTRACT, **_OUT}, ["contract_path"]),
        False,
    ),
    "firmware_sbom_export": (
        "Export <name>.fw-sbom.cdx.json (CycloneDX 1.5) of the declared firmware components",
        _schema({**_CONTRACT, **_OUT}, ["contract_path"]),
        False,
    ),
    "firmware_pinmap_export": (
        "Export <name>.fw-pinmap.json for electrical-circuit-agent",
        _schema({**_CONTRACT, **_OUT}, ["contract_path"]),
        False,
    ),
    "firmware_sim": (
        "Run one declared QEMU simulation",
        _schema(
            {**_CONTRACT, **_OUT, "simulation": {"type": "string"}}, ["contract_path", "simulation"]
        ),
        False,
    ),
    "firmware_debug": (
        "Scripted GDB session on a QEMU simulation (advisory evidence only)",
        _schema(
            {
                **_CONTRACT,
                **_OUT,
                "simulation": {"type": "string"},
                "elf": {"type": "string"},
                "breaks": _STRINGS,
                "prints": _STRINGS,
            },
            ["contract_path", "simulation"],
        ),
        False,
    ),
    "firmware_request": (
        "Write a change request (*.fw-request.json) to a sister agent",
        _schema(
            {
                **_CONTRACT,
                **_OUT,
                "target": {"type": "string"},
                "risk": {"type": "string", "enum": ["low", "high"]},
                "change": {"type": "string"},
                "rationale": {"type": "string"},
                "nets": _STRINGS,
                "failing_checks": _STRINGS,
                "decision_refs": _STRINGS,
            },
            ["contract_path", "target", "risk", "change", "rationale"],
        ),
        False,
    ),
    "firmware_profile": (
        "Summarize a bundled MCU profile; full includes pad functions",
        _schema({"profile": {"type": "string"}, "full": {"type": "boolean"}}, ["profile"]),
        True,
    ),
    "firmware_render": (
        "Render pin map / gate report / sim timeline / HCP chart PNGs (report "
        "view reruns static gates; sim view re-evaluates existing sim-*.log "
        "transcripts and never runs QEMU; hcp view needs a flow section)",
        _schema(
            {
                **_CONTRACT,
                **_OUT,
                "views": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": ["pinmap", "report", "sim", "hcp"],
                    },
                },
            },
            ["contract_path"],
        ),
        False,
    ),
    "firmware_hcp": (
        "Validate a contract flow section or a standalone *.hcp.json HCP "
        "chart; writes <name>.hcp DSL, .hcp.svg/.png renders and "
        ".hcp-lint.json findings (deterministic; fail-closed on structure)",
        _schema(
            {
                "chart_path": {"type": "string"},
                **_OUT,
            },
            ["chart_path"],
        ),
        False,
    ),
    "firmware_ux_inbox": (
        "List ux-creator SLP v2 requests: new, stale, blocked or answered",
        _schema({"workspace": {"type": "string"}}, []),
        True,
    ),
    "firmware_ux_respond": (
        "Answer a ux-creator SLP v2 request (writes <id>.ux-response.json)",
        _schema(
            {
                "request": {"type": "string"},
                "status": {
                    "type": "string",
                    "enum": [
                        "accepted",
                        "in_progress",
                        "done",
                        "rejected",
                        "deferred",
                        "needs_info",
                    ],
                },
                "reason": {"type": "string"},
                "artifacts": _STRINGS,
                "gate_verdicts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "gate": {"type": "string"},
                            "verdict": {
                                "type": "string",
                                "enum": ["pass", "fail", "unknown"],
                            },
                        },
                        "required": ["gate", "verdict"],
                    },
                },
                "decision_refs": _STRINGS,
                "impression_refs": _STRINGS,
                "questions_for_user": _STRINGS,
                "report_paths": _STRINGS,
                "workspace": {"type": "string"},
            },
            ["request", "status"],
        ),
        False,
    ),
    "firmware_record_decision": (
        "Record a design decision (VibeBB Record Protocol): first principles, at least "
        "two options with pros/cons, the chosen option, a rationale of 200+ chars, "
        "evidence paths (hashed) or references, assumptions, unknowns, risks, revisit "
        "trigger. Record one for every non-trivial choice without being asked.",
        DecisionInput.model_json_schema(),
        False,
    ),
    "firmware_record_impression": (
        "Record the long-form impression that closes a stage (400+ chars, 3+ "
        "sentences): what you noticed, what works, what worries you, how a maker or "
        "user would read it, what to do next. Binds the stage artifacts by sha256; "
        "record it after the final regeneration.",
        StageImpressionInput.model_json_schema(),
        False,
    ),
    "firmware_record_vision_review": (
        "Record what you thought after looking at an image (400+ char impression plus "
        "findings). Bind it to image_path (hashed) or to the source_event_id of an "
        "inspect_image_with_vision event. Required for every image you viewed.",
        VisionReviewInput.model_json_schema(),
        False,
    ),
    "firmware_records_status": (
        "Counts of decision / impression / vision-review records and the last "
        "Stop-hook verdict listing records this session still owes.",
        _schema({}, []),
        True,
    ),
    "firmware_record_reconcile": (
        "Compare independent reviews of one image: [primary, blind] (round 1) or "
        "[primary, blind, tiebreak] (round 2, the last); a round-2 split stays unknown.",
        ReconcileInput.model_json_schema(),
        False,
    ),
    "firmware_record_insight": (
        "Move an impression insight through tried/adopted/rejected/deferred/superseded; "
        "a rejected insight returns only with revisits and new evidence.",
        InsightStatusInput.model_json_schema(),
        False,
    ),
    "firmware_record_song_receipt": (
        "Receive a bard song addressed to firmware; a receipt never feeds a gate and "
        "never asks bard for another song.",
        SongReceiptInput.model_json_schema(),
        False,
    ),
    "firmware_record_read": (
        "Record that a sister artifact was taken in; resolves the impressions bound to it.",
        ReadInput.model_json_schema(),
        False,
    ),
    "firmware_records_digest": (
        "Family-wide impression digest: integrity per plugin, open concerns, disputes, "
        "unanswered reads, insights, split reviews and undelivered songs.",
        _schema({}, []),
        True,
    ),
    "firmware_records_search": (
        "Search every plugin's impressions by text, plugin, stage, artifact, severity or "
        "open concerns; logs with broken integrity are listed separately.",
        _schema(
            {
                "query": {"type": "string"},
                "system": {"type": "string"},
                "kind": {"type": "string", "enum": ["stage_impression", "vision_review"]},
                "stage": {"type": "string"},
                "artifact": {"type": "string"},
                "severity": {"type": "string", "enum": ["info", "warning", "error"]},
                "open_only": {"type": "boolean"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            },
            [],
        ),
        True,
    ),
}


def _scoped_tool(name: str) -> bool:
    return (name in TOOLS and not TOOLS[name][2]) or name.startswith(
        ("firmware_record", "firmware_ux_")
    )


def _workspace_schema(schema: dict[str, object]) -> dict[str, object]:
    properties = cast(Mapping[str, object], schema.get("properties", {}))
    required = cast(list[str], schema.get("required", []))
    return {
        **schema,
        "properties": {
            **properties,
            "workspace": {
                "type": "string",
                "description": "Absolute path of the selected conversation workspace.",
            },
        },
        "required": [*required, "workspace"],
    }


def tool_specs() -> list[types.Tool]:
    return [
        types.Tool(
            name=name,
            description=description,
            input_schema=_workspace_schema(schema) if _scoped_tool(name) else schema,
            annotations=types.ToolAnnotations(read_only_hint=read_only),
        )
        for name, (description, schema, read_only) in TOOLS.items()
    ]


async def list_tools(
    ctx: ServerRequestContext | None, params: types.PaginatedRequestParams | None
) -> types.ListToolsResult:
    return types.ListToolsResult(tools=tool_specs())


def _str(arguments: dict[str, object], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{key} must be a non-empty string")
    return value


def _path(arguments: dict[str, object], key: str, root: Path | None) -> Path:
    return workspace_path(_str(arguments, key), root)


def _opt_path(arguments: dict[str, object], key: str, root: Path | None) -> Path | None:
    value = arguments.get(key)
    return workspace_path(value, root) if isinstance(value, str) and value else None


def _opt_path_str(
    arguments: dict[str, object], key: str, base: Path, root: Path | None
) -> str | None:
    value = arguments.get(key)
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = base / path
    return str(workspace_path(path, root))


def _strs(arguments: dict[str, object], key: str) -> list[str]:
    value = arguments.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{key} must be a list of strings")
    items: list[str] = []
    for item in value:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(item, str):
            raise ValueError(f"{key} must be a list of strings")
        items.append(item)
    return items


def dispatch(name: str, arguments: dict[str, object]) -> service.Json:
    root = None
    if _scoped_tool(name):
        arguments = arguments.copy()
        value = arguments.pop("workspace", None)
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError("workspace must be the absolute path of the conversation workspace")
        root = workspace_path(value)
        if not root.is_dir():
            raise ValueError("workspace must be an existing directory")

    def output_dir(input_key: str = "contract_path") -> Path:
        explicit = _opt_path(arguments, "out_dir", root)
        path = explicit or workspace_path(
            workspace_path(_str(arguments, input_key), root).parent / "fw-reports", root
        )
        reject_symlinks(path)
        return path

    handlers: dict[str, Callable[[], service.Json]] = {
        "firmware_doctor": service.doctor_payload,
        "firmware_validate": lambda: service.validate_payload(
            _path(arguments, "contract_path", root)
        ),
        "firmware_check": lambda: service.gates_payload(
            _path(arguments, "contract_path", root), output_dir(), full=False, root=root
        ),
        "firmware_gates": lambda: service.gates_payload(
            _path(arguments, "contract_path", root), output_dir(), full=True, root=root
        ),
        "firmware_pins": lambda: service.pins_payload(
            _path(arguments, "contract_path", root), root=root
        ),
        "firmware_cues": lambda: service.cues_payload(
            _path(arguments, "contract_path", root), root=root
        ),
        "firmware_fpga_regs": lambda: service.fpga_regs_payload(
            _path(arguments, "contract_path", root), root=root
        ),
        "firmware_mrubyc": lambda: service.mrubyc_payload(
            _path(arguments, "contract_path", root), root=root
        ),
        "firmware_power_export": lambda: service.power_payload(
            _path(arguments, "contract_path", root), output_dir(), root=root
        ),
        "firmware_ftm": lambda: service.ftm_payload(
            _path(arguments, "contract_path", root), root=root
        ),
        "firmware_production_export": lambda: service.production_payload(
            _path(arguments, "contract_path", root), output_dir(), root=root
        ),
        "firmware_sbom_export": lambda: service.sbom_payload(
            _path(arguments, "contract_path", root), output_dir(), root=root
        ),
        "firmware_pinmap_export": lambda: service.pinmap_payload(
            _path(arguments, "contract_path", root), output_dir(), root=root
        ),
        "firmware_sim": lambda: service.sim_payload(
            _path(arguments, "contract_path", root),
            _str(arguments, "simulation"),
            output_dir(),
        ),
        "firmware_debug": lambda: service.debug_payload(
            _path(arguments, "contract_path", root),
            _str(arguments, "simulation"),
            _opt_path_str(arguments, "elf", _path(arguments, "contract_path", root).parent, root),
            _strs(arguments, "breaks"),
            _strs(arguments, "prints"),
            output_dir(),
        ),
        "firmware_request": lambda: service.request_payload(
            _path(arguments, "contract_path", root),
            output_dir(),
            target=_str(arguments, "target"),
            risk=_str(arguments, "risk"),
            change=_str(arguments, "change"),
            rationale=_str(arguments, "rationale"),
            nets=_strs(arguments, "nets"),
            failing_checks=_strs(arguments, "failing_checks"),
            root=root,
            decision_refs=_strs(arguments, "decision_refs"),
        ),
        "firmware_profile": lambda: service.profile_payload(
            _str(arguments, "profile"), summary=arguments.get("full") is not True
        ),
        "firmware_record_decision": lambda: service.record_write_payload(
            "decision", arguments, root
        ),
        "firmware_record_impression": lambda: service.record_write_payload(
            "impression", arguments, root
        ),
        "firmware_record_vision_review": lambda: service.record_write_payload(
            "vision-review", arguments, root
        ),
        "firmware_records_status": lambda: service.records_status_payload(root),
        "firmware_record_reconcile": lambda: service.record_write_payload(
            "reconcile", arguments, root
        ),
        "firmware_record_insight": lambda: service.record_write_payload("insight", arguments, root),
        "firmware_record_song_receipt": lambda: service.record_write_payload(
            "song-receipt", arguments, root
        ),
        "firmware_record_read": lambda: service.record_write_payload("read", arguments, root),
        "firmware_records_digest": lambda: service.records_digest_payload(root),
        "firmware_records_search": lambda: service.records_search_payload(arguments, root),
        "firmware_ux_inbox": lambda: service.ux_inbox_payload(root),
        "firmware_ux_respond": lambda: service.ux_respond_payload(root, arguments),
        "firmware_render": lambda: service.render_payload(
            _path(arguments, "contract_path", root),
            output_dir(),
            _strs(arguments, "views"),
            root=root,
        ),
        "firmware_hcp": lambda: service.hcp_payload(
            _path(arguments, "chart_path", root), output_dir("chart_path")
        ),
    }
    handler = handlers.get(name)
    if handler is None:
        return {"verdict": "fail", "detail": f"unknown tool {name}"}
    return handler()


_IMAGE_TOOLS = {
    "firmware_gates",
    "firmware_check",
    "firmware_pinmap_export",
    "firmware_sim",
    "firmware_render",
    "firmware_hcp",
}
_MAX_INLINE_IMAGES = 4
_MAX_IMAGE_BYTES = 4 * 1024 * 1024


def _inline_images(payload: service.Json) -> list[types.ImageContent]:
    """Inline written PNGs as ImageContent so a vision model sees them."""
    written = payload.get("written")
    if not isinstance(written, list):
        return []
    images: list[types.ImageContent] = []
    skipped: list[str] = []
    for entry in cast(list[object], written):
        path = Path(str(entry))
        if path.suffix != ".png":
            continue
        if len(images) >= _MAX_INLINE_IMAGES:
            skipped.append(str(path))
            continue
        try:
            if not path.is_file() or path.stat().st_size > _MAX_IMAGE_BYTES:
                skipped.append(str(path))
                continue
            data = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError:
            skipped.append(str(path))
            continue
        images.append(
            types.ImageContent(
                type="image",
                data=data,
                mime_type="image/png",
                _meta=_vrp.rendered_image_metadata(path, base64.b64decode(data), "firmware"),
            )
        )
    if skipped:
        payload["images_skipped"] = skipped
    return images


async def call_tool(
    ctx: ServerRequestContext | None, params: types.CallToolRequestParams
) -> types.CallToolResult:
    name, arguments = params.name, params.arguments or {}
    spec = next((tool for tool in tool_specs() if tool.name == name), None)
    if spec is not None:
        errors = sorted(
            Draft202012Validator(spec.input_schema).iter_errors(  # pyright: ignore[reportUnknownMemberType]
                arguments
            ),
            key=lambda error: list(error.absolute_path),
        )
        if errors:
            first = errors[0]
            key = ".".join(str(part) for part in first.absolute_path)
            message = first.message if not key else f"'{key}': {first.message}"
            return types.CallToolResult(
                content=_with_image_metadata(
                    [types.TextContent(type="text", text=f"Input validation error: {message}")]
                ),
                is_error=True,
            )
    is_error = False
    payload: service.Json
    try:
        payload = await asyncio.to_thread(dispatch, name, arguments)
        is_error = name not in TOOLS
    except Exception as exc:  # fail-closed transport
        payload = {"verdict": "fail", "detail": f"{name} error: {exc}"}
        is_error = True
    content: list[types.ContentBlock] = []
    if name in _IMAGE_TOOLS:
        content += _inline_images(payload)
    content.insert(
        0,
        types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False, indent=2)),
    )
    return types.CallToolResult(content=_with_image_metadata(content), is_error=is_error)


async def _run() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name=f"firmware-mcp/{__version__}",
                server_version=__version__,
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


def main() -> None:
    asyncio.run(_run())


server: Server = Server(
    f"firmware-mcp/{__version__}", on_list_tools=list_tools, on_call_tool=call_tool
)


def _with_image_metadata(content: Sequence[types.ContentBlock]) -> list[types.ContentBlock]:
    """Keep producer identity in text because SDK image conversion can omit metadata."""
    inline_images: list[dict[str, object]] = []
    for block in content:
        if not isinstance(block, types.ImageContent):
            continue
        identity: object = (block.meta or {}).get("vibebb_image_identity")
        if not isinstance(identity, dict):
            continue
        claim = cast(dict[str, object], identity)
        inline_images.append(
            {
                "path": claim.get("path"),
                "sha256": claim.get("sha256"),
                "attached": True,
                "identity_status": "bound",
                "image_identity": claim,
            }
        )
    if not inline_images:
        return list(content)
    return [
        *content,
        types.TextContent(type="text", text=json.dumps({"inline_images": inline_images})),
    ]


if __name__ == "__main__":
    main()
