"""Export the local LIVE event index without copying images."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bt.training_index import export


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--confirmed-only",action="store_true")
    a = p.parse_args()
    print("Indexed",export(a.folder,a.output,a.confirmed_only),"events")
