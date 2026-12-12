"""The offline package layout, resolved once from the package root.

The released ZIP looks like this (see docs/OFFLINE_AUDIT.md for why each part
is there):

    kartsim-train-fedora-x86_64-vX.Y.Z/
      VERSION  README.md  LICENSE
      bin/            kart-native-env, uv, node, python (small launchers)
      client/         the game client sources the JS env server is bundled from
      kart-train/     the trainer (webclone/rl) and its docs
      kart-native/    the C++ engine sources
      assets/         __p3553 indexes + the player-provided p3553 containers
      configs/        ppo.yaml
      offline/        python, python-wheels, node, node-packages, system-rpms
      manifests/      build/dependency/runtime/asset manifests + SHA256SUMS
      scripts/        the scripts listed in docs/INSTALL.md
      docs/

From a git checkout the same accessors point at the repository, which is what
the build uses before staging.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import util


@dataclass(frozen=True)
class Layout:
    root: Path

    @property
    def version_file(self) -> Path:
        return self.root / "VERSION"

    @property
    def bin(self) -> Path:
        return self.root / "bin"

    @property
    def client(self) -> Path:
        return self.root / "client"

    @property
    def kart_train(self) -> Path:
        return self.root / "kart-train"

    @property
    def kart_native(self) -> Path:
        return self.root / "kart-native"

    @property
    def webclone(self) -> Path:
        return self.kart_train / "webclone"

    @property
    def rl(self) -> Path:
        return self.webclone / "rl"

    @property
    def trainer(self) -> Path:
        return self.rl / "train.py"

    @property
    def assets(self) -> Path:
        return self.root / "assets"

    @property
    def asset_packs(self) -> Path:
        return self.assets / "p3553"

    @property
    def asset_indexes(self) -> Path:
        return self.assets / "__p3553"

    @property
    def site(self) -> Path:
        """Where the trainer looks for the resource mirror (webclone/site)."""
        return self.webclone / "site"

    @property
    def upstream(self) -> Path:
        """webclone/KartSim-src: the build copy of client/ the trainer bundles from."""
        return self.webclone / "KartSim-src"

    @property
    def upstream_client(self) -> Path:
        return self.upstream / "client"

    @property
    def venv(self) -> Path:
        return self.kart_train / ".venv"

    @property
    def venv_python(self) -> Path:
        return self.venv / "bin" / "python"

    @property
    def offline(self) -> Path:
        return self.root / "offline"

    @property
    def python_runtime(self) -> Path:
        return self.offline / "python"

    @property
    def wheels(self) -> Path:
        return self.offline / "python-wheels"

    @property
    def wheels_cuda(self) -> Path:
        """cu128 wheelhouse; travels as a separate archive because it is over 2 GiB."""
        return self.offline / "python-wheels-cuda"

    @property
    def node(self) -> Path:
        return self.offline / "node"

    @property
    def node_bin(self) -> Path:
        return self.node / "bin" / "node"

    @property
    def npm_cache(self) -> Path:
        return self.offline / "node-packages"

    @property
    def rpms(self) -> Path:
        return self.offline / "system-rpms"

    @property
    def manifests(self) -> Path:
        return self.root / "manifests"

    @property
    def checksums(self) -> Path:
        return self.offline / "checksums"

    @property
    def state_file(self) -> Path:
        return self.offline / "install-state.json"

    @property
    def configs(self) -> Path:
        return self.root / "configs"

    @property
    def docs(self) -> Path:
        return self.root / "docs"

    @property
    def scripts(self) -> Path:
        return self.root / "scripts"

    @property
    def uv(self) -> Path:
        return self.bin / "uv"

    @property
    def native_binary(self) -> Path:
        return self.bin / "kart-native-env"

    def version(self) -> str:
        try:
            return self.version_file.read_text("utf-8").strip()
        except OSError:
            return "unknown"

    def build_info(self) -> dict:
        return util.read_json(self.manifests / "build-info.json", {}) or {}

    def manifest(self, name: str) -> dict:
        return util.read_json(self.manifests / name, {}) or {}

    def state(self) -> dict:
        return util.read_json(self.state_file, {}) or {}

    def save_state(self, value: dict) -> None:
        util.write_json(self.state_file, value)


def layout(root: Path | None = None) -> Layout:
    base = Path(root) if root else util.package_root()
    return Layout(base.resolve())
