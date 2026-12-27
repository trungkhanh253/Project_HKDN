"""Fetch verified optional model files. Never overwrite existing weights."""
import argparse
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen
from app.validation.models import ASSETS, checked


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", type=Path, default=Path("models/quality"))
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    args.dir.mkdir(parents=True, exist_ok=True)
    for name, (url, expected) in ASSETS.items():
        target = args.dir / name
        if not args.verify_only and not target.exists():
            with urlopen(url, timeout=180) as response:
                data = response.read()
            if sha256(data).hexdigest() != expected:
                raise ValueError(f"Checksum mismatch: {name}")
            with target.open("xb") as stream:
                stream.write(data)
        checked(target, name)
        print(f"{name} SHA256 {expected}")


if __name__ == "__main__":
    main()

