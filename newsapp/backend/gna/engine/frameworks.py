"""Event-specific frameworks (SRS §4): what each release measures, and how each
outcome usually travels to gold through rates, the dollar and real yields.

These are documented economic relationships, used for EXPLANATION and scenario
text. They do not decide direction: the study showed that knowing the usual
channel does not let you predict, before the print, which way it will surprise.
"""
from __future__ import annotations

from dataclasses import dataclass

from gna.events import EventType


@dataclass(frozen=True)
class Component:
    key: str            # field name used by the calendar feed and the report
    label: str
    series: str | None  # BLS series id, or None if no free series exists
    transform: str      # "mm" (% m/m), "yy" (% y/y), "diff" (monthly change), "level"
    unit: str


@dataclass(frozen=True)
class Framework:
    event: EventType
    components: tuple[Component, ...]
    what_it_measures: str
    hot_means: str      # outcome above expectations
    cold_means: str     # outcome below expectations
    mixed_means: str
    hot_label: str
    cold_label: str
    cautions: tuple[str, ...]


NFP = Framework(
    EventType.NFP,
    (
        Component("payrolls_k", "Non-farm payrolls", "CES0000000001", "diff", "k jobs"),
        Component("unemployment_rate", "Unemployment rate", "LNS14000000", "level", "%"),
        Component("ahe_mm", "Average hourly earnings", "CES0500000003", "mm", "% m/m"),
        Component("participation", "Labour force participation", "LNS11300000", "level", "%"),
    ),
    "The US labour market: jobs added, unemployment, and wage growth.",
    "Strong jobs and wages make the Fed less likely to cut. Yields and the dollar usually rise, which tends to push gold down.",
    "Weak jobs or wages raise the odds of Fed cuts. Yields and the dollar usually fall, which tends to lift gold.",
    "When payrolls and wages or unemployment point different ways, the market often follows wages and unemployment, not the headline.",
    "Strong labour data", "Weak labour data",
    (
        "Revisions to the previous two months can outweigh the headline.",
        "A big payroll number with falling wages is not clearly hawkish.",
        "The first move after 08:30 ET often reverses within the hour.",
    ),
)

CPI = Framework(
    EventType.CPI,
    (
        Component("cpi_mm", "Headline CPI", "CUSR0000SA0", "mm", "% m/m"),
        Component("core_cpi_mm", "Core CPI (ex food & energy)", "CUSR0000SA0L1E", "mm", "% m/m"),
        Component("cpi_yy", "Headline CPI", "CUSR0000SA0", "yy", "% y/y"),
        Component("core_cpi_yy", "Core CPI", "CUSR0000SA0L1E", "yy", "% y/y"),
    ),
    "Consumer inflation. Core CPI drives the Fed's view more than the headline does.",
    "Hotter inflation lowers the odds of Fed cuts and lifts real yields, which usually weighs on gold.",
    "Cooler inflation raises the odds of cuts and lowers real yields, which usually supports gold.",
    "If headline and core split, core usually decides the reaction.",
    "Hot inflation", "Cool inflation",
    (
        "Gold is also an inflation hedge: in high-inflation stretches a hot print has sometimes lifted gold.",
        "Energy swings move the headline but are mostly ignored by the Fed.",
    ),
)

PPI = Framework(
    EventType.PPI,
    (
        Component("ppi_mm", "PPI final demand", "WPSFD4", "mm", "% m/m"),
        Component("core_ppi_mm", "Core PPI (ex food & energy)", "WPSFD4131", "mm", "% m/m"),
        Component("ppi_yy", "PPI final demand", "WPSFD4", "yy", "% y/y"),
    ),
    "Prices received by US producers: an early read on inflation that may reach consumers.",
    "Hot producer prices hint that consumer inflation may stay firm. That is mildly hawkish and mildly negative for gold.",
    "Cool producer prices hint at easing consumer inflation. That is mildly dovish and mildly positive for gold.",
    "PPI usually moves gold less than CPI. When it comes after CPI in the same month, much of it is already known.",
    "Hot producer prices", "Cool producer prices",
    (
        "PPI's pass-through to CPI is partial and lagged.",
        "Trade-services margins make monthly PPI noisy.",
    ),
)

FOMC = Framework(
    EventType.FOMC,
    (
        Component("fed_funds_upper", "Fed funds rate (upper bound)", None, "level", "%"),
    ),
    "The Fed's rate decision, statement, and (most meetings) projections and Chair's press conference.",
    "A hawkish surprise (fewer cuts, or a higher path than priced) lifts real yields and the dollar, which usually weighs on gold.",
    "A dovish surprise (more cuts, or a lower path than priced) lowers real yields, which usually supports gold.",
    "An expected decision with mixed guidance often leaves the press conference to set direction, sometimes reversing the first move.",
    "Hawkish surprise", "Dovish surprise",
    (
        "A rate cut is NOT automatically bullish for gold: if a cut was fully priced and guidance is cautious, gold can fall.",
        "The press conference 30 minutes later often moves gold more than the statement.",
        "Projections (dot plot) at March/June/Sept/Dec meetings can outweigh the decision itself.",
    ),
)

FRAMEWORKS = {f.event: f for f in (NFP, CPI, PPI, FOMC)}
