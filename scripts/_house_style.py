"""Portfolio Tier-1 figure house style (SciencePlots + Okabe-Ito).

Apply once at the top of any data-driven figure script:

    import _house_style as hs
    hs.apply()
    ...
    fig.savefig(path_png, dpi=600)   # raster
    hs.save_vector(fig, path_pdf)     # embedded-font vector

Tier 1 of the two-tier portfolio standard: matplotlib restyled via
plt.style.use(['science','nature','no-latex']) plus the shared Okabe-Ito
colourblind-safe palette. Vector output embeds fonts (TrueType, fonttype 42)
so PDFs/EPS are press-safe. Flowcharts (architecture, PRISMA) are out of scope
(Mermaid domain); this is for data-driven figures only.
"""
import matplotlib

# Okabe-Ito colourblind-safe palette (shared identities across the portfolio).
OKABE_ITO = {
    "black": "#000000", "orange": "#E69F00", "skyblue": "#56B4E9",
    "green": "#009E73", "yellow": "#F0E442", "blue": "#0072B2",
    "vermil": "#D55E00", "purple": "#CC79A7", "grey": "#999999",
}
# Ordered categorical cycle (high-contrast first).
CYCLE = [OKABE_ITO[k] for k in ("blue", "vermil", "green", "orange", "skyblue", "purple", "grey")]
# Sequential blue ramp for heatmaps / ordered series.
SEQ_RAMP = ["#f7fbff", "#c6dbef", "#6baed6", "#2171b5", "#08306b"]

# Journal column widths (inches): single ~3.5", 1.5-col ~5.0", double ~7.2".
COL = {"single": 3.5, "onehalf": 5.0, "double": 7.2}


def apply():
    """Activate SciencePlots nature style + Okabe-Ito cycle + font embedding."""
    try:
        import scienceplots  # noqa: F401
        matplotlib.pyplot.style.use(["science", "nature", "no-latex"])
    except Exception:
        pass
    import matplotlib.pyplot as plt
    from cycler import cycler
    plt.rcParams.update({
        "axes.prop_cycle": cycler(color=CYCLE),
        "pdf.fonttype": 42,   # embed TrueType (no Type-3) -> press-safe
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "figure.dpi": 150,
        "savefig.dpi": 600,
        "savefig.bbox": "tight",
        "axes.grid": False,
    })


def save_vector(fig, path):
    """Save a font-embedded vector copy (PDF/EPS by extension)."""
    fig.savefig(str(path), bbox_inches="tight")
