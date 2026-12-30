"""Regenerate the four-wave timing figures from the archived measurements."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dispersion"))
from tile import flight_fig, layout_fig, overlap_fig, pairs_fig
from matplotlib import pyplot as plt


def main():
    for name, draw in [("four_flight", flight_fig), ("four_layouts", layout_fig),
                       ("four_overlap", overlap_fig), ("four_pairs", pairs_fig)]:
        fig = draw()
        fig.savefig(HERE / f"{name}.png", dpi=165)
        plt.close(fig)


if __name__ == "__main__":
    main()
