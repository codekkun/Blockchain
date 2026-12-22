"""Build the pinned experimental Linux Orderer using the same Go toolchain as Fabric 2.2.15."""
import hashlib
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / ".deps/local-rate"
SHA = "c6b7e7f3362620210588193c107ea6e56745510c50394f19553c7840fa1344ff"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    archive = OUT / "fabric.tar.gz"
    if not archive.exists():
        subprocess.run(["curl", "-fLsS", "--retry", "2", "-o", str(archive),
                        "https://codeload.github.com/hyperledger/fabric/tar.gz/refs/tags/v2.2.15"], check=True)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected source archive for 79c8cc279fa6f18747cfe2a15d352468a202b5c4")
    subprocess.run(["docker", "run", "--rm", "--network=none",
                    "-v", f"{OUT}:/out", "-v", f"{HERE}:/src:ro",
                    "-v", "fedchain22-buildcache:/root/.cache/go-build",
                    "--entrypoint", "bash", "hyperledger/fabric-tools:2.2.15", "/src/build.sh"], check=True)


if __name__ == "__main__":
    main()
