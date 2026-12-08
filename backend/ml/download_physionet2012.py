"""Download the PhysioNet/CinC Challenge 2012 data (open access, no login) into data/physionet2012/raw.

    python -m ml.download_physionet2012

The data is not stored in this repository; it comes straight from PhysioNet:
https://physionet.org/content/challenge-2012/1.0.0/ (Open Data Commons Attribution License v1.0).
"""
import sys
import urllib.request
from pathlib import Path

BASE = "https://physionet.org/files/challenge-2012/1.0.0/"
FILES = {  # name: expected size in bytes
    "set-a.tar.gz": 6632372,
    "set-b.tar.gz": 6652690,
    "set-c.tar.gz": 6600293,
    "Outcomes-a.txt": 79219,
    "Outcomes-b.txt": 79149,
    "Outcomes-c.txt": 79191,
}
RAW = Path(__file__).resolve().parent.parent / "data" / "physionet2012" / "raw"


def main() -> int:
    RAW.mkdir(parents=True, exist_ok=True)
    for name, size in FILES.items():
        dest = RAW / name
        if dest.exists() and dest.stat().st_size == size:
            print(f"  {name}: already here")
            continue
        print(f"  {name}: downloading from PhysioNet...")
        tmp = dest.with_suffix(dest.suffix + ".part")
        urllib.request.urlretrieve(BASE + name, tmp)
        if tmp.stat().st_size != size:
            tmp.unlink()
            print(f"  {name}: unexpected size, please download it by hand from {BASE}")
            return 1
        tmp.replace(dest)
    print(f"PhysioNet 2012 data is in {RAW}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
