"""Chart and card builders for the dashboard.

Every function here is pure: data and a Palette in, an Altair chart or an
HTML string out. That keeps them testable without a browser, and keeps the
chart rules in one place instead of on every page: thin marks, one hue per
entity, reference lines dashed and labelled with their name and number,
and text in the text inks, never in a series color.
"""

from __future__ import annotations

import base64
import html
import math
import re

import altair as alt
import numpy as np
import pandas as pd

from serviceperf.config import KPI
from serviceperf.dashboard.theme import KPI_STATUS, QUALITY_STATUS, STATUS, Palette
from serviceperf.metrics import decimals, fmt_value

FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'
BAR = 20  # px: the palette caps bars at 24 so each row keeps some air
ROW = 30  # px per bar row
DASH = [6, 4]
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

UNIT_TITLES = {
    "count": "Count",
    "percent": "Share",
    "ratio": "Ratio",
    "days": "Days",
    "hours": "Hours",
    "minutes": "Minutes",
    "seconds": "Seconds",
    "currency": "Dollars",
    "score": "Score",
}

METHOD_LABELS = {
    "A/B test": "A/B test",
    "interrupted time series": "Interrupted time series",
    "before and after": "Before and after",
}


# --------------------------------------------------------------------------
# Numbers as text
# --------------------------------------------------------------------------


def short_label(label: str) -> str:
    """'September 2026' -> 'Sep 2026', so a delta line fits on a card."""
    return re.sub(r"\b(" + "|".join(MONTHS) + r")\b", lambda m: m.group(1)[:3], label)


def compact(kpi: KPI, v) -> str:
    """Stat-tile style: 1,284 stays whole, 36,120 becomes 36.1K, 4,210,000 $4.21M."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "n/a"
    if kpi.unit not in ("count", "currency") or abs(v) < 10_000:
        return fmt_value(kpi, v)
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= size:
            scaled = v / size
            digits = max(0, 2 - int(math.floor(math.log10(abs(scaled)))))
            text = f"{scaled:,.{digits}f}{suffix}"
            return f"${text}" if kpi.unit == "currency" else text
    return fmt_value(kpi, v)  # pragma: no cover - the loop always returns above 10,000


def delta(kpi: KPI, new, old) -> tuple[str, str] | None:
    """The signed change for a card, and whether it is better, worse, same or neutral."""
    if new is None or old is None or any(math.isnan(x) for x in (new, old)):
        return None
    d = decimals(kpi)
    diff = new - old
    if kpi.unit == "percent":
        text = f"{diff * 100:+,.{d}f} pts"
        same = round(diff * 100, d) == 0
    elif kpi.unit == "count" and old:
        rel = diff / old * 100
        text = f"{rel:+,.1f}%"
        same = round(rel, 1) == 0
    else:
        text = ("+" if diff >= 0 else "-") + fmt_value(kpi, abs(diff))
        same = round(diff, d) == 0
    if same:
        return "no change", "same"
    if kpi.direction == "neutral":
        return text, "neutral"
    better = (diff > 0) == (kpi.direction == "higher_is_better")
    return text, "better" if better else "worse"


def d3_format(kpi: KPI) -> str:
    """Axis tick format: trailing zeros trimmed so a narrow range still reads."""
    if kpi.unit == "percent":
        return ".1~%"
    if kpi.unit == "currency":
        return "$,.2~f"
    return ",.2~f"


# Counts in full under 10,000 and compact above, the axis rule in the palette.
COMPACT_AXIS = (
    "abs(datum.value) >= 1e6 ? format(datum.value / 1e6, ',.1~f') + 'M'"
    " : abs(datum.value) >= 1e4 ? format(datum.value / 1e3, ',.0f') + 'K'"
    " : format(datum.value, ',')"
)


def value_axis(kpi: KPI, title: str | None = None, **kw) -> alt.Axis:
    if kpi.unit == "count":
        return alt.Axis(title=title, labelExpr=COMPACT_AXIS, **kw)
    return alt.Axis(title=title, format=d3_format(kpi), **kw)


# --------------------------------------------------------------------------
# Chart chrome
# --------------------------------------------------------------------------


def styled(chart, pal: Palette):
    """The shared chrome: the surface, recessive hairline axes, text inks, one sans."""
    return (
        chart.configure(font=FONT, background=pal.surface, padding=8)
        .configure_view(stroke=None)
        .configure_axis(
            domainColor=pal.axis,
            domainWidth=1,
            gridColor=pal.grid,
            gridWidth=1,
            tickColor=pal.axis,
            labelColor=pal.ink2,
            titleColor=pal.ink2,
            labelFontSize=12,
            titleFontSize=12,
            titleFontWeight="normal",
            labelPadding=4,
        )
        .configure_axisX(grid=False, labelAngle=0)
        .configure_legend(
            labelColor=pal.ink2, titleColor=pal.ink2, labelFontSize=12, titleFontSize=12
        )
        .configure_header(labelColor=pal.ink, labelFontSize=12, labelAnchor="start")
        .configure_text(color=pal.ink2, fontSize=12)
    )


def _label(pal: Palette, **kw) -> dict:
    return {"color": pal.ink2, "fontSize": 12, **kw}


def reference_line(
    value: float, name: str, pal: Palette, axis: str = "y", scale=None, axis_def=None
):
    """A dashed 1.5px rule in the secondary ink that ends in its name and number.

    Pass the chart's own scale and axis: Vega-Lite merges the layers of a shared
    scale into one axis, and a layer with a different (or no) axis definition
    can change or remove it.
    """
    d = pd.DataFrame({"v": [value], "name": [name]})
    channel = alt.X if axis == "x" else alt.Y
    pos = channel(
        "v:Q",
        scale=scale if scale is not None else alt.Undefined,
        axis=axis_def if axis_def is not None else alt.Undefined,
    )
    enc = {axis: pos}
    rule = alt.Chart(d).mark_rule(color=pal.ink2, strokeWidth=1.5, strokeDash=DASH).encode(**enc)
    if axis == "y":
        # Just outside the plot's right edge, where no data point can sit on it.
        text = (
            alt.Chart(d)
            .mark_text(**_label(pal, align="left", baseline="middle", dx=6))
            .encode(y=pos, x=alt.value("width"), text="name:N")
        )
    else:
        text = (
            alt.Chart(d)
            .mark_text(**_label(pal, align="left", baseline="top", dx=4))
            .encode(x=pos, y=alt.value(0), text="name:N")
        )
    return rule, text


# --------------------------------------------------------------------------
# Icons and the KPI card (stat tile)
# --------------------------------------------------------------------------

_GLYPHS = {
    "check": '<path d="M4.5 8.2l2.3 2.3 4.7-4.9" fill="none" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round" stroke="{fg}"/>',
    "alert": '<path d="M8 4.4v4.4" stroke-width="1.8" stroke-linecap="round" stroke="{fg}"/>'
    '<circle cx="8" cy="11.3" r="1.05" fill="{fg}"/>',
    "cross": '<path d="M5.4 5.4l5.2 5.2M10.6 5.4l-5.2 5.2" stroke-width="1.8" '
    'stroke-linecap="round" stroke="{fg}"/>',
    "dash": '<path d="M5 8h6" stroke-width="1.8" stroke-linecap="round" stroke="{fg}"/>',
}


def svg_img(svg: str, width: int, height: int, alt: str = "") -> str:
    """An SVG as an <img> data URI.

    st.html sanitizes with the HTML profile, which strips inline <svg> but
    keeps images, so icons and sparklines travel as pictures. An empty alt
    marks an icon as decoration when a text label sits beside it.
    """
    data = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return (
        f'<img src="data:image/svg+xml;base64,{data}" width="{width}" height="{height}" '
        f'alt="{html.escape(alt)}" style="flex:none; display:block">'
    )


def status_icon_svg(role: str | None, glyph: str, pal: Palette, size: int = 16) -> str:
    """A filled status disc with its glyph; 'no target' is an outlined disc."""
    if role is None:
        disc = f'<circle cx="8" cy="8" r="7" fill="none" stroke="{pal.ink2}" stroke-width="1.2"/>'
        fg = pal.ink2
    else:
        disc = f'<circle cx="8" cy="8" r="8" fill="{STATUS[role]}"/>'
        # Near-black on the warning yellow, white on the others: the palette's rule.
        fg = "#0b0b0b" if role == "warning" else "#ffffff"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 16 16">{disc}{_GLYPHS[glyph].format(fg=fg)}</svg>'
    )


def status_icon(role: str | None, glyph: str, pal: Palette, size: int = 16) -> str:
    return svg_img(status_icon_svg(role, glyph, pal, size), size, size)


def status_badge(status: str, pal: Palette, kind: str = "kpi", extra: str = "") -> str:
    table = KPI_STATUS if kind == "kpi" else QUALITY_STATUS
    role, glyph, label = table[status]
    text = html.escape(label + (f" {extra}" if extra else ""))
    return f'<span class="sp-status">{status_icon(role, glyph, pal)}<span>{text}</span></span>'


def sparkline_svg(values, pal: Palette, width: int = 112, height: int = 30) -> str:
    """The card trend: the de-emphasis ink, with the current period in the accent."""
    v = [float(x) for x in values if x is not None and not math.isnan(float(x))]
    if len(v) < 2:
        return ""
    lo, hi = min(v), max(v)
    span = (hi - lo) or 1.0
    pad = 5
    xs = [pad + i * (width - 2 * pad) / (len(v) - 1) for i in range(len(v))]
    ys = [height - pad - (x - lo) / span * (height - 2 * pad) for x in v]
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys, strict=True))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<polyline points="{pts}" fill="none" stroke="{pal.ink2}" stroke-width="1.5" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
        f'<circle cx="{xs[-1]:.1f}" cy="{ys[-1]:.1f}" r="4" fill="{pal.accent}" '
        f'stroke="{pal.surface}" stroke-width="2"/></svg>'
    )


def sparkline(values, pal: Palette, width: int = 112, height: int = 30, label: str = "") -> str:
    svg = sparkline_svg(values, pal, width, height)
    return svg_img(svg, width, height, alt=label) if svg else ""


def _arrow(direction: str, color: str) -> str:
    path = "M6 2.5l4 5H2z" if direction == "up" else "M6 9.5l4-5H2z"
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
        f'<path d="{path}" fill="{color}"/></svg>'
    )
    return svg_img(svg, 12, 12)


def card_css(pal: Palette) -> str:
    return f"""<style>
.sp-grid {{display:grid; grid-template-columns:repeat(auto-fill, minmax(250px, 1fr));
  gap:12px; margin:4px 0 8px 0; font-family:{FONT};}}
.sp-card {{background:{pal.surface}; border:1px solid {pal.border}; border-radius:10px;
  padding:14px 16px 12px 16px; display:flex; flex-direction:column; gap:6px; min-width:0;}}
.sp-card-label {{color:{pal.ink}; font-size:14px; font-weight:600; line-height:1.3;}}
.sp-card-period {{color:{pal.ink2}; font-size:12px;}}
.sp-card-main {{display:flex; align-items:flex-end; justify-content:space-between; gap:8px;}}
.sp-card-value {{color:{pal.ink}; font-size:28px; font-weight:600; line-height:1.15;}}
.sp-card-delta {{display:flex; align-items:center; gap:5px; font-size:13px; color:{pal.ink2};
  flex-wrap:wrap;}}
.sp-card-foot {{margin-top:2px;}}
.sp-status {{display:inline-flex; align-items:center; gap:6px; font-size:13px;
  color:{pal.ink};}}
.sp-strong {{font-weight:600;}}
.sp-row {{display:flex; flex-wrap:wrap; gap:18px; align-items:center; margin:2px 0 10px 0;
  font-family:{FONT}; font-size:14px; color:{pal.ink};}}
.sp-legend {{display:flex; flex-wrap:wrap; gap:16px; align-items:center; font-size:12px;
  color:{pal.ink2}; margin:0 0 4px 2px; font-family:{FONT};}}
.sp-legend span {{display:inline-flex; align-items:center; gap:6px;}}
.sp-meter {{display:grid; grid-template-columns:minmax(140px, 260px) 1fr 64px; gap:10px;
  align-items:center; font-size:13px; color:{pal.ink}; margin:6px 0; font-family:{FONT};}}
.sp-meter-track {{height:8px; border-radius:4px; background:{pal.track}; overflow:hidden;}}
.sp-meter-fill {{height:8px; border-radius:4px; background:{pal.accent};}}
.sp-num {{font-variant-numeric:tabular-nums; text-align:right; color:{pal.ink};}}
.sp-muted {{color:{pal.ink2};}}
.sp-list {{margin:4px 0; padding:0; list-style:none; font-family:{FONT};}}
.sp-list li {{display:flex; gap:8px; align-items:flex-start; margin:6px 0; font-size:14px;
  color:{pal.ink}; line-height:1.4;}}
</style>"""


def kpi_card(summary: dict, kpi: KPI, values: pd.Series, pal: Palette) -> str:
    """One KPI as a stat tile: label, value, delta against a named period, status, trend."""
    latest = summary.get("latest")
    name = html.escape(kpi.name)
    if latest is None:
        return (
            f'<div class="sp-card"><div class="sp-card-label">{name}</div>'
            '<div class="sp-card-period">No complete period yet</div></div>'
        )
    value = latest["value"]
    full = html.escape(fmt_value(kpi, value))
    parts = [
        f'<div class="sp-card" title="{name}: {full} in {html.escape(latest["period_label"])}">',
        f'<div class="sp-card-label">{name}</div>',
        f'<div class="sp-card-period">{html.escape(latest["period_label"])}</div>',
        '<div class="sp-card-main">'
        f'<div class="sp-card-value">{html.escape(compact(kpi, value))}</div>'
        + sparkline(
            list(values.tail(12)),
            pal,
            label=f"{kpi.name}, last {min(len(values), 12)} periods",
        )
        + "</div>",
    ]
    prev = latest.get("previous")
    change = delta(kpi, value, prev["value"]) if prev else None
    if change:
        text, verdict = change
        vs = f"vs {html.escape(short_label(prev['period_label']))}"
        if verdict == "same":
            parts.append(f'<div class="sp-card-delta">No change {vs}</div>')
        else:
            up = text.startswith("+")
            arrow_color = {"better": pal.up_good, "worse": STATUS["critical"]}.get(
                verdict, pal.ink2
            )
            # Only the good case wears a color in its text: the success ink passes
            # contrast; the critical red is kept to the arrow, with the word beside it.
            text_color = pal.up_good if verdict == "better" else pal.ink
            word = "" if verdict == "neutral" else f' <span class="sp-muted">({verdict})</span>'
            parts.append(
                f'<div class="sp-card-delta">{_arrow("up" if up else "down", arrow_color)}'
                f'<span class="sp-strong" style="color:{text_color}">{html.escape(text)}</span>'
                f"<span>{vs}</span>{word}</div>"
            )
    target = ""
    if kpi.target is not None:
        target = f"({fmt_value(kpi, kpi.target)})"
    parts.append(
        f'<div class="sp-card-foot">{status_badge(latest["status"], pal, extra=target)}</div></div>'
    )
    return "".join(parts)


def card_grid(cards: list[str], pal: Palette) -> str:
    return card_css(pal) + '<div class="sp-grid">' + "".join(cards) + "</div>"


def status_counts(summary: list[dict]) -> dict[str, int]:
    out = {k: 0 for k in KPI_STATUS}
    for s in summary:
        status = (s.get("latest") or {}).get("status")
        if status in out:
            out[status] += 1
    return out


def status_row(counts: dict[str, int], pal: Palette) -> str:
    items = []
    for status, n in counts.items():
        role, glyph, label = KPI_STATUS[status]
        items.append(
            f'<span class="sp-status">{status_icon(role, glyph, pal)}'
            f'<span><span class="sp-strong">{n}</span> {html.escape(label.lower())}</span></span>'
        )
    return card_css(pal) + '<div class="sp-row">' + "".join(items) + "</div>"


def _names(items: list[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def overview_sentence(summary: list[dict], kpis) -> str:
    """The overview in words: how many KPIs met their target, and which did not."""
    counts = status_counts(summary)
    with_target = counts["met"] + counts["near"] + counts["not met"]
    total = len(summary)
    if with_target == 0:
        return "No KPI has a target, so the cards show values and changes only."
    have = "has" if with_target == 1 else "have"
    text = (
        f"{with_target} of the {total} KPIs {have} a target. In the latest reported period, "
        f"{counts['met']} met it, {counts['near']} came close and {counts['not met']} fell short."
    )
    for status, lead in (("not met", "Short of target"), ("near", "Close to target")):
        items = []
        for s in summary:
            latest = s.get("latest")
            if latest and latest["status"] == status:
                kpi = kpis.get(s["id"])
                items.append(
                    f"{kpi.name} ({fmt_value(kpi, latest['value'])} against "
                    f"{fmt_value(kpi, kpi.target)})"
                )
        if items:
            text += f" {lead}: {_names(items)}."
    return text


def overview_table(summary: list[dict], kpis) -> pd.DataFrame:
    rows = []
    for s in summary:
        kpi = kpis.get(s["id"])
        latest = s.get("latest") or {}
        prev = latest.get("previous")
        change = delta(kpi, latest.get("value"), prev["value"]) if prev else None
        rows.append(
            {
                "Group": kpi.group,
                "KPI": kpi.name,
                "Period": latest.get("period_label", ""),
                "Value": fmt_value(kpi, latest.get("value")),
                "Change on the period before": change[0] if change else "",
                "Better or worse": change[1] if change and change[1] != "neutral" else "",
                "Target": fmt_value(kpi, kpi.target) if kpi.target is not None else "",
                "Status": KPI_STATUS[latest["status"]][2] if latest else "",
            }
        )
    return pd.DataFrame(rows)


def legend(items: list[tuple[str, str]], pal: Palette) -> str:
    """An HTML legend: (swatch image, name) pairs, names in the secondary ink."""
    body = "".join(f"<span>{svg}{html.escape(name)}</span>" for svg, name in items)
    return card_css(pal) + f'<div class="sp-legend">{body}</div>'


def swatch_dot(color: str, pal: Palette) -> str:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
        f'<circle cx="6" cy="6" r="4" fill="{color}" stroke="{pal.surface}" '
        'stroke-width="2"/></svg>'
    )
    return svg_img(svg, 12, 12)


def swatch_line(color: str, dashed: bool = False) -> str:
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="12" viewBox="0 0 22 12">'
        f'<path d="M1 6h20" stroke="{color}" stroke-width="2"{dash} stroke-linecap="round"/></svg>'
    )
    return svg_img(svg, 22, 12)


# --------------------------------------------------------------------------
# Trends
# --------------------------------------------------------------------------


def trend_frame(series: pd.DataFrame, kpi: KPI) -> pd.DataFrame:
    """The periods a trend shows: complete ones, reported or provisional."""
    s = series[series["complete"] & series["value"].notna()].copy()
    s["shown"] = [fmt_value(kpi, v) for v in s["value"]]
    s["kind"] = np.where(s["reportable"], "Reported", "Provisional: still maturing")
    s["flag"] = np.where(s["anomaly"], "Unusual for the time of year", "")
    return s.reset_index(drop=True)


def trend_chart(series: pd.DataFrame, kpi: KPI, pal: Palette, height: int = 300):
    s = trend_frame(series, kpi)
    rep = s[s["reportable"]]
    prov = s[~s["reportable"]]
    # The dashed tail starts at the last reported point so the two segments join.
    tail = pd.concat([rep.tail(1), prov]) if len(prov) else prov
    domain = list(s["value"]) + ([kpi.target] if kpi.target is not None else [])
    scale = alt.Scale(zero=kpi.unit == "count", domain=_padded(domain, kpi.unit == "count"))
    y_axis = value_axis(kpi, UNIT_TITLES[kpi.unit], tickCount=5)
    y = alt.Y("value:Q", scale=scale, axis=y_axis)
    x = alt.X("period_start:T", title=None, axis=alt.Axis(tickCount=6))
    tooltip = [
        alt.Tooltip("period_label:N", title="Period"),
        alt.Tooltip("shown:N", title=kpi.name),
        alt.Tooltip("kind:N", title="Status"),
    ]
    if s["anomaly"].any():
        tooltip.append(alt.Tooltip("flag:N", title="Note"))
    layers = []
    if kpi.target is not None:
        name = f"Target {fmt_value(kpi, kpi.target)}"
        layers.extend(reference_line(kpi.target, name, pal, scale=scale, axis_def=y_axis))
    line = alt.Chart(rep).mark_line(strokeWidth=2, color=pal.accent, strokeJoin="round")
    layers.append(line.encode(x=x, y=y))
    if len(prov):
        layers.append(
            alt.Chart(tail)
            .mark_line(strokeWidth=2, color=pal.accent, strokeDash=[4, 4])
            .encode(x=x, y=y)
        )
        layers.append(
            alt.Chart(prov)
            .mark_point(size=64, filled=True, fill=pal.surface, stroke=pal.accent, strokeWidth=2)
            .encode(x=x, y=y)
        )
    flagged = s[s["anomaly"]]
    if len(flagged):
        layers.append(
            alt.Chart(flagged)
            .mark_point(size=220, filled=False, stroke=pal.ink, strokeWidth=1.5)
            .encode(x=x, y=y)
        )
    layers.extend(_crosshair(s, x, y, tooltip, pal))
    return styled(alt.layer(*layers).properties(height=height, width="container"), pal)


def _padded(values, zero: bool) -> list[float]:
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.08 or abs(hi) * 0.05 or 1.0
    return [0.0 if zero else lo - pad, hi + pad]


def _crosshair(df: pd.DataFrame, x, y, tooltip, pal: Palette, field: str = "period_start"):
    """The hover layer: a rule and a ringed point at the nearest period, with a tooltip."""
    hover = alt.selection_point(
        fields=[field], nearest=True, on="pointerover", clear="pointerout", empty=False
    )
    base = alt.Chart(df).encode(x=x)
    # Wide invisible targets make the whole plot hoverable, not just the line.
    targets = base.mark_point(size=400, opacity=0).encode(y=y, tooltip=tooltip).add_params(hover)
    rule = base.mark_rule(color=pal.axis, strokeWidth=1).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0))
    )
    point = base.mark_point(
        size=64, filled=True, fill=pal.accent, stroke=pal.surface, strokeWidth=2
    ).encode(y=y, opacity=alt.condition(hover, alt.value(1), alt.value(0)))
    return [rule, point, targets]


def trend_table(series: pd.DataFrame, kpi: KPI) -> pd.DataFrame:
    s = trend_frame(series, kpi)
    out = pd.DataFrame(
        {
            "Period": s["period_label"],
            kpi.name: s["shown"],
            "Status against target": s["status"],
            "Reported": np.where(s["reportable"], "yes", "provisional"),
        }
    )
    if s["anomaly"].any():
        out["Note"] = s["flag"]
    return out


# --------------------------------------------------------------------------
# Drill-down
# --------------------------------------------------------------------------


def latest_by_member(
    dims: pd.DataFrame, kpi_id: str, dimension: str, min_denominator: float = 30
) -> tuple[pd.DataFrame, str | None, int]:
    """Members in the latest reportable period, dropping rates on too few cases.

    A rate over a handful of cases swings wildly, so it would top or tail a
    ranking by chance. Returns the frame (highest value first, ties broken by
    volume), the period label and how many members were left out for that reason.
    """
    d = dims[(dims["kpi_id"] == kpi_id) & (dims["dimension"] == dimension) & dims["reportable"]]
    if d.empty:
        return d, None, 0
    last = d["period_start"].max()
    d = d[d["period_start"] == last].copy()
    label = str(d["period_label"].iloc[0])
    dropped = 0
    if d["denominator"].notna().any():
        small = d["denominator"].fillna(0) < min_denominator
        dropped = int(small.sum())
        d = d[~small]
    d = order_members(d[d["value"].notna()], ascending=False)
    return d, label, dropped


def order_members(d: pd.DataFrame, ascending: bool) -> pd.DataFrame:
    """Sort by value; among equal values the bigger member comes first."""
    d = d.assign(_size=d["denominator"] if d["denominator"].notna().any() else d["value"])
    d = d.sort_values(["value", "_size"], ascending=[ascending, False], kind="stable")
    return d.drop(columns="_size").reset_index(drop=True)


def worst_first(kpi: KPI) -> bool | None:
    """Whether 'worst first' means lowest first; None when no direction is better."""
    return {"higher_is_better": True, "lower_is_better": False}.get(kpi.direction)


def ranked_bars(d: pd.DataFrame, kpi: KPI, pal: Palette, label_col: str = "member"):
    """Nominal categories ranked, one hue, the value at each bar's tip."""
    d = d.copy()
    d["shown"] = [fmt_value(kpi, v) for v in d["value"]]
    order = list(d[label_col])
    y = alt.Y(
        f"{label_col}:N",
        sort=order,
        title=None,
        axis=alt.Axis(labelLimit=240, ticks=False, domain=False, labelColor=pal.ink),
    )
    hi = float(d["value"].max()) if len(d) else 1.0
    x = alt.X("value:Q", title=None, axis=None, scale=alt.Scale(domain=[0, hi * 1.18 or 1]))
    tooltip = [alt.Tooltip(f"{label_col}:N", title="Name"), alt.Tooltip("shown:N", title=kpi.name)]
    if "denominator" in d and d["denominator"].notna().any():
        d["cases"] = d["denominator"].map(lambda v: f"{v:,.0f}")
        tooltip.append(alt.Tooltip("cases:N", title="Cases"))
    base = alt.Chart(d).encode(y=y, x=x, tooltip=tooltip)
    bars = base.mark_bar(size=BAR, cornerRadiusEnd=4, color=pal.accent)
    tips = base.mark_text(**_label(pal, align="left", dx=6, color=pal.ink)).encode(text="shown:N")
    height = max(ROW * len(d), 60)
    return styled(alt.layer(bars, tips).properties(height=height, width="container"), pal)


def member_trends(dims: pd.DataFrame, kpi: KPI, dimension: str, members: list[str], pal: Palette):
    """Small multiples: one panel per member, one hue, a shared scale."""
    d = dims[
        (dims["kpi_id"] == kpi.id)
        & (dims["dimension"] == dimension)
        & dims["reportable"]
        & dims["member"].isin(members)
    ].copy()
    d["shown"] = [fmt_value(kpi, v) for v in d["value"]]
    chart = (
        alt.Chart(d)
        .mark_line(strokeWidth=2, color=pal.accent)
        .encode(
            x=alt.X("period_start:T", title=None, axis=alt.Axis(tickCount="year", format="%Y")),
            y=alt.Y("value:Q", axis=value_axis(kpi, None, tickCount=3)),
            tooltip=[
                alt.Tooltip("member:N", title="Name"),
                alt.Tooltip("period_label:N", title="Period"),
                alt.Tooltip("shown:N", title=kpi.name),
            ],
        )
        .properties(width=200, height=110)
        .facet(
            facet=alt.Facet("member:N", sort=members, title=None),
            columns=3,
            spacing={"row": 18, "column": 18},
        )
    )
    return styled(chart, pal)


def _lead(name: str) -> str:
    """'Share of calls answered' -> 'share of calls answered'; 'ePermit' and 'ALIS' stay."""
    return name[0].lower() + name[1:] if name[:2].istitle() else name


def drill_sentence(d: pd.DataFrame, kpi: KPI, dimension: str, label: str, dropped: int) -> str:
    noun = dimension.replace("_", " ")
    if d.empty:
        return f"No {noun} has enough cases to rank in {label}."
    shown = d["value"].map(lambda v: fmt_value(kpi, v))
    hi, lo = d["value"].idxmax(), d["value"].idxmin()
    name = _lead(kpi.name)

    def end(i) -> str:
        ties = int((shown == shown[i]).sum())
        who = d.loc[i, "member"] if ties == 1 else f"{ties} of them"
        return f"{shown[i]} ({who})"

    if len(d) == 1:
        text = f"In {label}, {name} was {shown[hi]} for {d.loc[hi, 'member']}, the only {noun}"
        text += " with enough cases to rank."
    elif shown[hi] == shown[lo]:
        text = f"In {label}, {name} was {shown[hi]} for all {len(d)} values of {noun}."
    else:
        text = (
            f"In {label}, {name} ranged from {end(lo)} to {end(hi)} "
            f"across {len(d)} values of {noun}."
        )
    if dropped:
        text += (
            f" {dropped} with fewer than 30 cases {'is' if dropped == 1 else 'are'} left out,"
            " because a rate on so few cases moves by chance."
        )
    return text


# --------------------------------------------------------------------------
# Release impact
# --------------------------------------------------------------------------


def impact_scale(unit: str) -> tuple[float, str]:
    """Effects of a share read in percentage points; others in the KPI's own unit."""
    return (100.0, "points") if unit == "percent" else (1.0, unit if unit != "count" else "")


def its_frame(series: pd.DataFrame, impact: dict) -> pd.DataFrame:
    factor, _ = impact_scale(impact["unit"])
    d = series.copy()
    d["date"] = pd.to_datetime(d["date"])
    release = pd.Timestamp(impact["release_date"])
    d["segment"] = np.where(d["date"] < release, "before", "after")
    for c in ("rate", "fitted", "counterfactual"):
        d[c] = d[c] * factor
    d["observed_shown"] = d["rate"].map(lambda v: f"{v:.1f}")
    d["fitted_shown"] = d["fitted"].map(lambda v: f"{v:.1f}")
    d["projected_shown"] = d["counterfactual"].map(lambda v: "" if pd.isna(v) else f"{v:.1f}")
    d["trials_shown"] = d["trials"].map(lambda v: f"{v:,.0f}")
    return d


def its_step(impact: dict) -> str:
    """'week' or 'day': the bins the interrupted time series was fitted on."""
    return impact["methods"]["interrupted time series"].get("frequency", "week")


def its_chart(series: pd.DataFrame, impact: dict, pal: Palette, height: int = 320):
    d = its_frame(series, impact)
    factor, word = impact_scale(impact["unit"])
    unit_title = "Percent" if impact["unit"] == "percent" else UNIT_TITLES.get(impact["unit"], "")
    step = its_step(impact)
    title = f"{impact['kpi_name']} ({unit_title.lower()}), by {step}"
    vals = list(d["rate"]) + list(d["counterfactual"].dropna())
    y = alt.Y(
        "rate:Q",
        title=title,
        scale=alt.Scale(zero=False, domain=_padded(vals, False)),
        axis=alt.Axis(tickCount=5, format=",.0f"),
    )
    x = alt.X("date:T", title=None, axis=alt.Axis(tickCount=6, format="%b %Y"))
    layers = []
    excluded = impact.get("excluded")
    if excluded:
        band = pd.DataFrame({"start": [excluded[0]], "end": [excluded[1]], "name": ["Left out"]})
        band["start"] = pd.to_datetime(band["start"])
        band["end"] = pd.to_datetime(band["end"])
        layers.append(
            alt.Chart(band).mark_rect(color=pal.ink2, opacity=0.08).encode(x="start:T", x2="end:T")
        )
        layers.append(
            alt.Chart(band)
            .mark_text(**_label(pal, align="center", baseline="top", dy=4))
            .encode(x=alt.X("mid:T"), y=alt.value(0), text="name:N")
            .transform_calculate(mid="(toDate(datum.start) + toDate(datum.end)) / 2")
        )
    release = pd.DataFrame(
        {
            "date": [pd.Timestamp(impact["release_date"])],
            "name": [f"Release {_day(impact['release_date'])}"],
        }
    )
    layers.append(
        alt.Chart(release)
        .mark_rule(color=pal.ink2, strokeWidth=1.5, strokeDash=DASH)
        .encode(x="date:T")
    )
    layers.append(
        alt.Chart(release)
        .mark_text(**_label(pal, align="left", baseline="top", dx=5, dy=4))
        .encode(x="date:T", y=alt.value(0), text="name:N")
    )
    after = d[d["segment"] == "after"]
    layers.append(
        alt.Chart(after)
        .mark_line(strokeWidth=2, color=pal.ink2, strokeDash=DASH)
        .encode(x=x, y="counterfactual:Q")
    )
    layers.append(
        alt.Chart(d)
        .mark_line(strokeWidth=2, color=pal.accent)
        .encode(x=x, y="fitted:Q", detail="segment:N")
    )
    layers.append(
        alt.Chart(d)
        .mark_circle(size=64, color=pal.accent, opacity=1, stroke=pal.surface, strokeWidth=2)
        .encode(x=x, y=y)
    )
    tooltip = [
        alt.Tooltip(
            "date:T", title="Week starting" if step == "week" else "Day", format="%b %d, %Y"
        ),
        alt.Tooltip("observed_shown:N", title=f"Observed ({word or 'value'})"),
        alt.Tooltip("fitted_shown:N", title="Fitted"),
        alt.Tooltip("projected_shown:N", title="Projected without the release"),
        alt.Tooltip("trials_shown:N", title="Cases"),
    ]
    layers.extend(_crosshair(d, x, y, tooltip, pal, field="date"))
    return styled(alt.layer(*layers).properties(height=height, width="container"), pal)


def its_legend(pal: Palette, step: str = "week") -> str:
    return legend(
        [
            (swatch_dot(pal.accent, pal), f"Observed, each {step}"),
            (swatch_line(pal.accent), "Fitted trend"),
            (swatch_line(pal.ink2, dashed=True), "Projected without the release"),
        ],
        pal,
    )


def _day(iso: str) -> str:
    t = pd.Timestamp(iso)
    return f"{MONTHS[t.month - 1][:3]} {t.day}, {t.year}"


def forest_frame(impact: dict) -> pd.DataFrame:
    factor, word = impact_scale(impact["unit"])
    rows = []
    for key in ("A/B test", "interrupted time series", "before and after"):
        m = impact["methods"].get(key)
        if not m or m.get("estimate") is None:
            continue
        est, lo, hi = (m[k] * factor for k in ("estimate", "ci_low", "ci_high"))
        rows.append(
            {
                "method": METHOD_LABELS[key],
                "estimate": est,
                "low": lo,
                "high": hi,
                "label": f"{est:+.1f}",
                "interval": f"{lo:+.1f} to {hi:+.1f}",
                "contains_truth": m.get("contains_truth"),
            }
        )
    return pd.DataFrame(rows)


def forest_chart(impact: dict, pal: Palette):
    """Each method's estimate and interval against no change and, if known, the truth."""
    d = forest_frame(impact)
    factor, word = impact_scale(impact["unit"])
    level = round((1 - impact.get("alpha", 0.05)) * 100)
    edges = [0.0, *d["low"], *d["high"]]
    truth = impact.get("true_effect")
    if truth is not None:
        edges.append(truth * factor)
    lo, hi = min(edges), max(edges)
    pad = (hi - lo) * 0.12 or 1.0
    x_title = f"Estimated effect ({word}), with {level}% interval" if word else "Estimated effect"
    # Extra room on the right for the label past each interval's end.
    scale = alt.Scale(domain=[lo - pad, hi + 2 * pad])
    x_axis = alt.Axis(title=x_title, grid=True, tickCount=6)
    x = alt.X("estimate:Q", scale=scale, axis=x_axis)
    y = alt.Y(
        "method:N",
        sort=list(d["method"]),
        title=None,
        axis=alt.Axis(ticks=False, domain=False, labelColor=pal.ink, labelLimit=200),
    )
    tooltip = [
        alt.Tooltip("method:N", title="Method"),
        alt.Tooltip("label:N", title=f"Estimate ({word})" if word else "Estimate"),
        alt.Tooltip("interval:N", title=f"{level}% interval"),
    ]
    layers = list(reference_line(0.0, "No change 0", pal, "x", scale, x_axis))
    if truth is not None:
        name = f"True effect {truth * factor:+.1f}"
        layers.extend(reference_line(truth * factor, name, pal, "x", scale, x_axis))
    base = alt.Chart(d).encode(y=y, tooltip=tooltip)
    layers.append(
        base.mark_rule(strokeWidth=2, color=pal.accent, strokeCap="round").encode(
            x=alt.X("low:Q", scale=scale, axis=x_axis), x2="high:Q"
        )
    )
    layers.append(
        base.mark_circle(
            size=90, color=pal.accent, opacity=1, stroke=pal.surface, strokeWidth=2
        ).encode(x=x)
    )
    layers.append(
        base.mark_text(**_label(pal, color=pal.ink, align="left", dx=8)).encode(
            x=alt.X("high:Q", scale=scale, axis=x_axis), text="label:N"
        )
    )
    height = 70 * len(d) + 40
    return styled(alt.layer(*layers).properties(height=height, width="container"), pal)


def simulation_table(impact: dict) -> pd.DataFrame | None:
    sim = impact.get("simulation")
    if not sim:
        return None
    factor, word = impact_scale(impact["unit"])
    rows = []
    for key in ("A/B test", "interrupted time series", "before and after"):
        m = sim["methods"].get(key)
        if m is None:
            continue
        rows.append(
            {
                "Method": METHOD_LABELS.get(key, key),
                "Coverage": f"{m['coverage'] * 100:.1f}%",
                f"Bias ({word})": f"{m['bias'] * factor:+.2f}",
                f"Mean interval width ({word})": f"{m['mean_ci_width'] * factor:.2f}",
                f"RMSE ({word})": f"{m['rmse'] * factor:.2f}",
            }
        )
    return pd.DataFrame(rows)


def method_table(impact: dict) -> pd.DataFrame:
    d = forest_frame(impact)
    factor, word = impact_scale(impact["unit"])
    unit = f" ({word})" if word else ""
    out = pd.DataFrame(
        {
            "Method": d["method"],
            f"Estimate{unit}": d["label"],
            f"Interval{unit}": d["interval"],
        }
    )
    if impact.get("true_effect") is not None:
        out["Interval contains the true effect"] = d["contains_truth"].map(
            {True: "yes", False: "no", None: ""}
        )
    return out


# --------------------------------------------------------------------------
# Feedback themes
# --------------------------------------------------------------------------


def theme_names(feedback: dict) -> dict[int, str]:
    """Each theme's display name: the summarizer's name if it ran, else its top words."""
    return {t["theme"]: t.get("name") or t["label"] for t in feedback["themes"]}


def theme_frame(feedback: dict) -> pd.DataFrame:
    t = pd.DataFrame(feedback["themes"])
    t["label"] = t["theme"].map(theme_names(feedback))
    t["shown"] = t["share"].map(lambda v: f"{v * 100:.1f}%")
    t["comments_shown"] = t["comments"].map(lambda v: f"{v:,}")
    return t


def theme_bars(feedback: dict, pal: Palette):
    t = theme_frame(feedback).sort_values("share", ascending=False)
    order = list(t["label"])
    y = alt.Y(
        "label:N",
        sort=order,
        title=None,
        axis=alt.Axis(labelLimit=260, ticks=False, domain=False, labelColor=pal.ink),
    )
    x = alt.X("share:Q", axis=None, scale=alt.Scale(domain=[0, float(t["share"].max()) * 1.18]))
    tooltip = [
        alt.Tooltip("label:N", title="Theme"),
        alt.Tooltip("shown:N", title="Share of comments"),
        alt.Tooltip("comments_shown:N", title="Comments"),
    ]
    base = alt.Chart(t).encode(y=y, x=x, tooltip=tooltip)
    bars = base.mark_bar(size=BAR, cornerRadiusEnd=4, color=pal.accent)
    tips = base.mark_text(**_label(pal, align="left", dx=6, color=pal.ink)).encode(text="shown:N")
    return styled(alt.layer(bars, tips).properties(height=ROW * len(t), width="container"), pal)


def group_frame(feedback: dict) -> pd.DataFrame:
    g = feedback["groups"]
    first, second = g["order"]
    names = theme_names(feedback)
    rows = []
    for t in g["themes"]:
        rows.append(
            {
                "label": names.get(t["theme"], t["label"]),
                "first": t["shares"][first],
                "second": t["shares"][second],
                "change": t["change"],
                "ci_low": t["ci_low"],
                "ci_high": t["ci_high"],
            }
        )
    d = pd.DataFrame(rows)
    order = theme_frame(feedback).sort_values("share", ascending=False)["label"]
    d["label"] = pd.Categorical(d["label"], categories=list(order), ordered=True)
    return d.sort_values("label").reset_index(drop=True)


def dumbbell(feedback: dict, pal: Palette):
    """Each theme's share in the first group and the second, joined by a line."""
    g = feedback["groups"]
    first, second = g["order"]
    d = group_frame(feedback)
    d["label"] = d["label"].astype(str)
    long = d.melt(id_vars=["label"], value_vars=["first", "second"], var_name="which")
    long["group"] = long["which"].map({"first": first, "second": second})
    long["shown"] = long["value"].map(lambda v: f"{v * 100:.1f}%")
    order = list(d["label"])
    hi = float(long["value"].max())
    y = alt.Y(
        "label:N",
        sort=order,
        title=None,
        axis=alt.Axis(labelLimit=260, ticks=False, domain=False, labelColor=pal.ink),
    )
    scale = alt.Scale(domain=[0, hi * 1.1])
    x = alt.X(
        "value:Q",
        title="Share of the group's comments",
        scale=scale,
        axis=alt.Axis(format=".0%", grid=True, tickCount=5),
    )
    color = alt.Color(
        "group:N",
        scale=alt.Scale(domain=[first, second], range=[pal.series[0], pal.series[1]]),
        legend=alt.Legend(title=None, orient="top", direction="horizontal"),
    )
    links = (
        alt.Chart(d)
        .mark_rule(color=pal.axis, strokeWidth=2)
        .encode(y=y, x=alt.X("first:Q", scale=scale), x2="second:Q")
    )
    dots = (
        alt.Chart(long)
        .mark_circle(size=90, opacity=1, stroke=pal.surface, strokeWidth=2)
        .encode(
            y=y,
            x=x,
            color=color,
            tooltip=[
                alt.Tooltip("label:N", title="Theme"),
                alt.Tooltip("group:N", title="Group"),
                alt.Tooltip("shown:N", title="Share"),
            ],
        )
    )
    chart = alt.layer(links, dots).properties(height=ROW * len(d) + 70, width="container")
    return styled(chart, pal)


def group_table(feedback: dict) -> pd.DataFrame:
    g = feedback["groups"]
    first, second = g["order"]
    d = group_frame(feedback)
    level = round((1 - g.get("alpha", 0.05)) * 100)
    pairs = zip(d["ci_low"], d["ci_high"], strict=True)
    return pd.DataFrame(
        {
            "Theme": d["label"].astype(str),
            f"Share, {first}": d["first"].map(lambda v: f"{v * 100:.1f}%"),
            f"Share, {second}": d["second"].map(lambda v: f"{v * 100:.1f}%"),
            "Change (points)": d["change"].map(lambda v: f"{v * 100:+.1f}"),
            f"{level}% interval (points)": [f"{a * 100:+.1f} to {b * 100:+.1f}" for a, b in pairs],
        }
    )


def monthly_themes(monthly: pd.DataFrame, feedback: dict, pal: Palette):
    """Small multiples of each theme's share by month: one hue, a shared scale."""
    order = list(theme_frame(feedback).sort_values("share", ascending=False)["label"])
    d = monthly.copy()
    d["label"] = d["theme"].map(theme_names(feedback)).fillna(d["label"])
    d["month"] = pd.to_datetime(d["month"])
    d["shown"] = d["share"].map(lambda v: f"{v * 100:.1f}%")
    d["label_month"] = d["month"].dt.strftime("%b %Y")
    chart = (
        alt.Chart(d)
        .mark_line(strokeWidth=2, color=pal.accent)
        .encode(
            x=alt.X("month:T", title=None, axis=alt.Axis(tickCount="year", format="%Y")),
            y=alt.Y("share:Q", title=None, axis=alt.Axis(format=".0%", tickCount=3)),
            tooltip=[
                alt.Tooltip("label:N", title="Theme"),
                alt.Tooltip("label_month:N", title="Month"),
                alt.Tooltip("shown:N", title="Share"),
            ],
        )
        .properties(width=200, height=100)
        .facet(
            facet=alt.Facet("label:N", sort=order, title=None),
            columns=3,
            spacing={"row": 18, "column": 18},
        )
    )
    return styled(chart, pal)


# --------------------------------------------------------------------------
# Data quality
# --------------------------------------------------------------------------


def meters(rows: list[tuple[str, float]], pal: Palette) -> str:
    """Completeness as meters: the share filled on a lighter track of the same blue."""
    out = [card_css(pal)]
    for name, share in rows:
        pct = max(0.0, min(1.0, share)) * 100
        out.append(
            f'<div class="sp-meter"><span>{html.escape(name)}</span>'
            f'<div class="sp-meter-track" role="img" aria-label="{html.escape(name)}: '
            f'{pct:.1f}% filled"><div class="sp-meter-fill" style="width:{pct:.1f}%"></div></div>'
            f'<span class="sp-num">{pct:.1f}%</span></div>'
        )
    return "".join(out)


def check_list(checks: list[dict], pal: Palette) -> str:
    """The checks that did not pass, each with its status icon, label and numbers."""
    items = []
    for c in checks:
        role, glyph, label = QUALITY_STATUS[c["status"]]
        column = c.get("column") or ""
        where = c["source"] + (f".{column}" if column and not column.startswith("(") else "")
        rate = c["failure_rate"] * 100
        tol = c["tolerance"] * 100
        detail = f"{c['failures']:,} of {c['rows']:,} rows ({rate:.1f}%; tolerance {tol:.1f}%)"
        items.append(
            f"<li>{status_icon(role, glyph, pal)}<span><b>{html.escape(label)}</b>: "
            f"{html.escape(c['description'] or c['rule'])} "
            f'<span class="sp-muted">[{html.escape(where)}] {html.escape(detail)}</span>'
            "</span></li>"
        )
    return card_css(pal) + '<ul class="sp-list">' + "".join(items) + "</ul>"
