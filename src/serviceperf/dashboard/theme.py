"""Colors for the dashboard: the reference data-viz palette, light and dark.

Every value here comes from the palette's documented steps. The first
three categorical slots pass the color-vision checks in both modes; in
light mode, slots 2 and 3 sit below 3:1 contrast on white, so any chart
that uses them also has its values in labels or the table view.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    mode: str
    surface: str
    page: str
    ink: str
    ink2: str
    grid: str
    axis: str
    border: str
    series: tuple[str, ...]
    up_good: str
    track: str  # the unfilled part of a meter: a lighter step of the fill's ramp

    @property
    def accent(self) -> str:
        return self.series[0]


LIGHT = Palette(
    mode="light",
    surface="#ffffff",
    page="#f9f9f9",
    ink="#191919",
    ink2="#666666",
    grid="#e7e7e7",
    axis="#c2c2c2",
    border="rgba(11,11,11,0.10)",
    series=("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
    up_good="#006c10",
    track="#cce3fd",
)

DARK = Palette(
    mode="dark",
    surface="#191919",
    page="#0b0b0b",
    ink="#efefef",
    ink2="#9c9c9c",
    grid="#303030",
    axis="#474747",
    border="rgba(255,255,255,0.10)",
    series=("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
    up_good="#53c556",
    track="#0e3d7e",
)

# Status colors never follow the theme, and never appear without an icon
# and a label: on white, warning and serious sit below 3:1 by design.
STATUS = {"good": "#0aac23", "warning": "#fbb315", "serious": "#f18a59", "critical": "#dc3c3d"}

# What each KPI and quality status looks like: (status role, icon, label).
KPI_STATUS = {
    "met": ("good", "check", "Met target"),
    "near": ("warning", "alert", "Near target"),
    "not met": ("critical", "cross", "Target not met"),
    "no target": (None, "dash", "No target"),
}
QUALITY_STATUS = {
    "pass": ("good", "check", "Pass"),
    "warn": ("warning", "alert", "Within tolerance"),
    "fail": ("critical", "cross", "Fail"),
}


def palette(mode: str | None) -> Palette:
    return DARK if mode == "dark" else LIGHT


# Streamlit's own chrome (page, widgets, text) in the same two modes, so the
# charts' surfaces sit on the page plane they were validated against.
FONT = "system-ui, -apple-system, Segoe UI, sans-serif"


def streamlit_options() -> dict[str, str]:
    """Theme and privacy settings, as Streamlit config keys."""
    out = {
        "browser.gatherUsageStats": "false",
        # Readers of a published dashboard need no developer menu or Deploy button.
        "client.toolbarMode": "minimal",
        "theme.font": FONT,
    }
    for p in (LIGHT, DARK):
        out[f"theme.{p.mode}.primaryColor"] = p.accent
        out[f"theme.{p.mode}.backgroundColor"] = p.page
        out[f"theme.{p.mode}.secondaryBackgroundColor"] = p.surface
        out[f"theme.{p.mode}.textColor"] = p.ink
        out[f"theme.{p.mode}.borderColor"] = p.grid
    return out


def cli_flags() -> list[str]:
    """The options as streamlit run flags, for perf dashboard."""
    return [f"--{key}={value}" for key, value in streamlit_options().items()]


def config_toml() -> str:
    """The same options as .streamlit/config.toml, which Streamlit Community Cloud reads."""
    sections: dict[str, list[str]] = {}
    for key, value in streamlit_options().items():
        section, name = key.rsplit(".", 1)
        literal = value if value in ("true", "false") else f'"{value}"'
        sections.setdefault(section, []).append(f"{name} = {literal}")
    lines = [
        "# Written from the dashboard palette by",
        "#   python -m serviceperf.dashboard.theme .streamlit/config.toml",
        "# so edit theme.py, not this file. perf dashboard passes the same values as flags.",
    ]
    for section, items in sections.items():
        lines += ["", f"[{section}]", *items]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    import sys
    from pathlib import Path

    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(config_toml(), encoding="utf-8", newline="\n")
    else:
        print(config_toml(), end="")
