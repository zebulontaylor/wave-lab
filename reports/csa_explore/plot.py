"""Draw the carry-save figures from the archived timing and gate tables."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dispersion"))
from comparison import matched_fig, spread_fig
from clock_effects import clock_fig, glitch_fig
from propagation import repair_fig, saturation_fig
from matplotlib import pyplot as plt


def main():
    for name, draw in [("matched", matched_fig), ("clock", clock_fig), ("glitch", glitch_fig), ("spread", spread_fig),
                       ("saturation", saturation_fig), ("repair", repair_fig)]:
        fig = draw()
        fig.savefig(HERE / f"{name}.png", dpi=165)
        plt.close(fig)


if __name__ == "__main__":
    main()
