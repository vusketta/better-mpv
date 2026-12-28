"""Optional, file-local mpv image presets; never fetch or overwrite shader files."""
from pathlib import Path
import os
from typing import Any

PRESETS = {
    "soft": "Anime4K_Restore_CNN_Soft_L.glsl",
    "sharp": "Anime4K_Restore_CNN_L.glsl",
    "upscale": "ArtCNN_C4F32.glsl",
}
SUPPORTED_OUTPUTS = {"gpu", "gpu-next"}


def preset_paths(config_dir: str | None) -> dict[str, Path]:
    if not config_dir:
        return {}
    # Only this dedicated directory belongs to the picture controls. Files
    # installed elsewhere, including other shaders with identical names,
    # remain part of the user's custom chain.
    folder = Path(config_dir) / "shaders" / "better-mpv"
    return {name: folder / file for name, file in PRESETS.items()}


def installed_presets(paths: dict[str, Path]) -> list[str]:
    available = []
    for name, path in paths.items():
        try:
            if path.is_file() and 0 < path.stat().st_size <= 8 * 1024 * 1024:
                available.append(name)
        except OSError:
            pass
    return available


def chain_valid(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _path_key(value: str) -> str:
    return os.path.normcase(os.path.normpath(value))


def selection(paths: dict[str, Path], chain: Any) -> str:
    if not chain_valid(chain):
        return "off"
    known = {_path_key(str(path)): name for name, path in paths.items()}
    for item in reversed(chain):
        if _path_key(item) in known:
            return known[_path_key(item)]
    return "off"


def with_preset(paths: dict[str, Path], chain: list[str], name: str) -> list[str]:
    """Replace only the reserved preset; retain the order of every unrelated shader."""
    if not chain_valid(chain):
        raise ValueError("Invalid shader chain")
    if not isinstance(name, str) or (name != "off" and name not in installed_presets(paths)):
        raise ValueError("Preset unavailable")
    reserved = {_path_key(str(path)) for path in paths.values()}
    result = [item for item in chain if _path_key(item) not in reserved]
    if name != "off":
        result.append(str(paths[name]))
    return result


def same_chain(first: Any, second: Any) -> bool:
    return chain_valid(first) and chain_valid(second) and (
        list(map(_path_key, first)) == list(map(_path_key, second))
    )


def preferences(value: Any) -> dict[str, Any]:
    """Accept just independent, explicit choices, not arbitrary paths or options."""
    if not isinstance(value, dict):
        return {}
    clean = {}
    if isinstance(value.get("preset"), str) and value["preset"] in ("off", *PRESETS):
        clean["preset"] = value["preset"]
    if isinstance(value.get("deband"), bool):
        clean["deband"] = value["deband"]
    return clean
