"""Core semantic structural diffing for browser DOM and accessibility snapshots."""
import math
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Tuple


MODAL_ROLES: FrozenSet[str] = frozenset({"dialog", "alertdialog"})
ALERT_ROLES: FrozenSet[str] = frozenset({"alert", "status"})
INTERACTIVE_ROLES: FrozenSet[str] = frozenset({
    "button", "link", "textbox", "searchbox", "combobox", "checkbox",
    "radio", "switch", "tab", "menuitem", "option", "slider",
})
ERROR_KEYWORDS: Tuple[str, ...] = ("error", "invalid", "failed", "denied", "expired", "required", "warning")


@dataclass(frozen=True)
class _FlatNode:
    key: str
    role: str
    name: str
    value: str
    disabled: bool
    focused: bool
    checked: Optional[bool]
    expanded: Optional[bool]
    modal: bool
    bounds: Optional[Tuple[int, int, int, int]]
    path: str


@dataclass(frozen=True)
class DiffEvent:
    """Single semantic change detected between two browser snapshots."""

    kind: str  # MODAL_OPENED, ALERT_APPEARED, FOCUS_CHANGED, CONTROL_ADDED, CONTROL_REMOVED, STATE_CHANGED, VALUE_CHANGED, LAYOUT_SHIFT
    priority: int  # 1 (highest) .. 4 (lowest)
    key: str
    role: str
    name: str
    detail: str


@dataclass
class SnapshotDiff:
    """Structured diff summary between before and after DOM snapshots."""

    events: List[DiffEvent] = field(default_factory=list)
    before_count: int = 0
    after_count: int = 0
    modal_opened: bool = False
    alerts_appeared: List[str] = field(default_factory=list)
    focus_target: Optional[str] = None

    @property
    def has_changes(self) -> bool:
        return len(self.events) > 0

    def to_prompt_digest(self, max_items: int = 25) -> str:
        if not self.events:
            return "No semantic DOM changes detected."
        lines: List[str] = []
        for ev in self.events[:max_items]:
            label = f"{ev.role} {ev.name!r}".strip() if ev.name else ev.role
            lines.append(f"[{ev.kind}] {label}: {ev.detail}")
        if len(self.events) > max_items:
            lines.append(f"... (+{len(self.events) - max_items} more changes)")
        return "\n".join(lines)


def _norm_bounds(raw: Any) -> Optional[Tuple[int, int, int, int]]:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        return (int(round(raw[0])), int(round(raw[1])), int(round(raw[2])), int(round(raw[3])))
    if isinstance(raw, dict) and "width" in raw and "height" in raw:
        return (int(round(raw.get("x", 0))), int(round(raw.get("y", 0))), int(round(raw["width"])), int(round(raw["height"])))
    return None


def _flatten(tree: Dict[str, Any]) -> Dict[str, _FlatNode]:
    result: Dict[str, _FlatNode] = {}
    occ_counts: Dict[str, int] = {}

    def walk(node: Dict[str, Any], parent_path: str) -> None:
        if not isinstance(node, dict):
            return
        if node.get("hidden") is True or node.get("visible") is False:
            return
        role = str(node.get("role") or node.get("tag") or "generic").strip().lower()
        name = " ".join(str(node.get("name") or node.get("text") or "").split())
        value = "" if node.get("value") is None else str(node.get("value"))
        states = {str(s).lower() for s in (node.get("states") or ())}
        disabled = bool(node.get("disabled") is True or "disabled" in states)
        focused = bool(node.get("focused") is True or "focused" in states)
        checked = node.get("checked") if isinstance(node.get("checked"), bool) else ("checked" in states if "checked" in states else None)
        expanded = node.get("expanded") if isinstance(node.get("expanded"), bool) else ("expanded" in states if "expanded" in states else None)
        modal = bool(node.get("modal") is True or node.get("ariaModal") is True or role in MODAL_ROLES)
        bounds = _norm_bounds(node.get("bounds") or node.get("bbox"))

        path = f"{parent_path}/{role}"
        stable_id = node.get("backendNodeId") or node.get("id") or node.get("nodeId")
        if stable_id is not None and str(stable_id) != "":
            key = f"id:{stable_id}"
        else:
            sig = f"{path}|{name}"
            idx = occ_counts.get(sig, 0)
            occ_counts[sig] = idx + 1
            key = f"sig:{sig}#{idx}"

        result[key] = _FlatNode(
            key=key,
            role=role,
            name=name,
            value=value,
            disabled=disabled,
            focused=focused,
            checked=checked,
            expanded=expanded,
            modal=modal,
            bounds=bounds,
            path=path,
        )
        for ch in node.get("children") or ():
            walk(ch, path)

    if tree:
        walk(tree, "")
    return result


class DomSnapshotDiffer:
    """Computes prioritized semantic diffs between consecutive DOM/AX snapshots."""

    def __init__(self, min_layout_shift_px: float = 24.0) -> None:
        self.min_layout_shift_px = min_layout_shift_px

    def diff(self, before: Dict[str, Any], after: Dict[str, Any]) -> SnapshotDiff:
        b_map = _flatten(before)
        a_map = _flatten(after)
        events: List[DiffEvent] = []
        alerts: List[str] = []
        modal_opened = False
        focus_target: Optional[str] = None

        for key, a_node in a_map.items():
            if key not in b_map:
                if a_node.modal:
                    modal_opened = True
                    events.append(DiffEvent("MODAL_OPENED", 1, key, a_node.role, a_node.name, "Modal dialog appeared"))
                elif a_node.role in ALERT_ROLES or any(kw in a_node.name.lower() for kw in ERROR_KEYWORDS):
                    label = a_node.name or a_node.value or "Alert"
                    alerts.append(label)
                    events.append(DiffEvent("ALERT_APPEARED", 1, key, a_node.role, a_node.name, f"New alert/error: {label}"))
                elif a_node.role in INTERACTIVE_ROLES or a_node.name:
                    events.append(DiffEvent("CONTROL_ADDED", 2, key, a_node.role, a_node.name, "Element appeared"))
                if a_node.focused:
                    focus_target = a_node.name or a_node.role
                    events.append(DiffEvent("FOCUS_CHANGED", 2, key, a_node.role, a_node.name, "Focus moved to new element"))
                continue

            b_node = b_map[key]
            if not b_node.focused and a_node.focused:
                focus_target = a_node.name or a_node.role
                events.append(DiffEvent("FOCUS_CHANGED", 2, key, a_node.role, a_node.name, "Gained focus"))

            if b_node.disabled != a_node.disabled:
                state = "disabled" if a_node.disabled else "enabled"
                events.append(DiffEvent("STATE_CHANGED", 2, key, a_node.role, a_node.name, f"Control became {state}"))

            if b_node.checked != a_node.checked:
                events.append(DiffEvent("STATE_CHANGED", 3, key, a_node.role, a_node.name, f"checked: {b_node.checked} -> {a_node.checked}"))

            if b_node.expanded != a_node.expanded:
                events.append(DiffEvent("STATE_CHANGED", 3, key, a_node.role, a_node.name, f"expanded: {b_node.expanded} -> {a_node.expanded}"))

            if b_node.value != a_node.value:
                events.append(DiffEvent("VALUE_CHANGED", 3, key, a_node.role, a_node.name, f"value {b_node.value!r} -> {a_node.value!r}"))

            if b_node.bounds and a_node.bounds and (a_node.role in INTERACTIVE_ROLES or a_node.modal):
                dx = a_node.bounds[0] - b_node.bounds[0]
                dy = a_node.bounds[1] - b_node.bounds[1]
                dist = math.hypot(dx, dy)
                if dist >= self.min_layout_shift_px:
                    events.append(DiffEvent(
                        "LAYOUT_SHIFT", 4, key, a_node.role, a_node.name,
                        f"Moved {round(dist, 1)}px ({b_node.bounds[:2]} -> {a_node.bounds[:2]})",
                    ))

        for key, b_node in b_map.items():
            if key not in a_map and (b_node.role in INTERACTIVE_ROLES or b_node.modal):
                events.append(DiffEvent("CONTROL_REMOVED", 3, key, b_node.role, b_node.name, "Element removed"))

        events.sort(key=lambda e: (e.priority, e.kind, e.key))
        return SnapshotDiff(
            events=events,
            before_count=len(b_map),
            after_count=len(a_map),
            modal_opened=modal_opened,
            alerts_appeared=alerts,
            focus_target=focus_target,
        )
