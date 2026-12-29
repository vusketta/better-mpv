"""Plan recycling from indexed local videos, never a folder tree."""
from i18n import tr
from dataclasses import dataclass
import os
from pathlib import Path
import stat

from media import is_video_path, normalize_key


def confirm_missing_movies(files: list[tuple[Path, Path]]) -> bool:
    """Require both a missing path and a readable library before forgetting a card."""
    folders: dict[Path, dict[Path, set[str]]] = {}
    checked = set()
    for root, path in files:
        if path.parent != root and path.parent.parent != root:
            return False
        for directory in (root, path.parent):
            if directory in checked:
                continue
            try:
                info = directory.lstat()
            except FileNotFoundError:
                if directory == root:
                    return False
                continue
            if (not stat.S_ISDIR(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return False
            checked.add(directory)
        # A share can hide an existing file from directory listings.
        try:
            path.lstat()
        except FileNotFoundError:
            pass
        else:
            return False
        folders.setdefault(root, {}).setdefault(path.parent, set()).add(path.name.casefold())

    for root, groups in folders.items():
        with os.scandir(root) as entries:
            present = {entry.name.casefold() for entry in entries}
        for folder, names in groups.items():
            if folder == root:
                if not names.isdisjoint(present):
                    return False
            elif folder.name.casefold() in present:
                with os.scandir(folder) as entries:
                    if any(entry.name.casefold() in names for entry in entries):
                        return False
    return True


@dataclass(frozen=True)
class Video:
    path: Path
    device: int
    inode: int
    size: int
    modified: int


def inspect_video(path, roots):
    # Reject redirected directories, junctions and links, including targets
    # inside the same library. Keep the confirmed path as the deletion target.
    if not path.is_absolute() or not is_video_path(path.name) or ".." in path.parts:
        raise ValueError(tr("Недопустимый путь к видео"))
    if not any(root in path.parents for root in roots) or path.resolve(strict=True) != path:
        raise ValueError(tr("Файл вне папок библиотеки или доступен по ссылке"))
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(tr("Удаление ссылок и специальных файлов недоступно"))
    return Video(path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def check_playing(path, playing):
    if playing and normalize_key(path) == normalize_key(os.path.normpath(playing)):
        raise ValueError(tr("Сначала закройте это видео в плеере"))


def snapshot(show, roots, playing):
    paths = dict.fromkeys(Path(ep["path"]) for ep in show["episodes"] if not ep.get("missing"))
    if not paths or (show["kind"] == "movie" and len(paths) != 1):
        raise ValueError(tr("Список файлов изменился. Обновите библиотеку."))
    for path in paths:
        check_playing(path, playing)
    return tuple(inspect_video(path, roots) for path in paths)


def recycle(path):
    """Queue one shell item with FOFX_RECYCLEONDELETE and check cancellation."""
    import ctypes as ct
    from uuid import UUID

    def guid(value):
        return (ct.c_byte * 16).from_buffer_copy(UUID(value).bytes_le)

    def invoke(obj, index, *arguments):
        table = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
        method = ct.WINFUNCTYPE(ct.HRESULT, ct.c_void_p, *(type(arg) for arg in arguments))
        method(table[index])(obj, *arguments)

    operation = ct.c_void_p()
    item = ct.c_void_p()
    ole = ct.OleDLL("ole32")
    shell = ct.OleDLL("shell32")
    # Qt initializes COM on the Windows GUI thread.
    try:
        # A network share can silently bypass the local Recycle Bin.
        if ct.windll.kernel32.GetDriveTypeW(ct.c_wchar_p(path.anchor)) != 3:  # DRIVE_FIXED
            raise OSError
        ole.CoCreateInstance(guid("3ad05575-8857-4850-9277-11b85bdb8e09"), None, 1,
                             guid("947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8"), ct.byref(operation))
        shell.SHCreateItemFromParsingName(ct.c_wchar_p(str(path)), None,
                                          guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"), ct.byref(item))
        # IFileOperation: recycle, suppress shell UI, abort on first error.
        recycle_on_delete = 0x00080000
        early_failure = 0x00100000
        allow_undo = 0x0040
        silent = 0x0614
        invoke(operation, 5, ct.c_uint(recycle_on_delete | early_failure | allow_undo | silent))
        invoke(operation, 18, item, ct.c_void_p())  # DeleteItem
        invoke(operation, 21)  # PerformOperations
        aborted = ct.c_int()
        invoke(operation, 22, ct.pointer(aborted))
        if aborted.value or path.exists():
            raise OSError
    except OSError as exc:
        raise OSError(tr("Не удалось переместить файл в корзину.")) from exc
    finally:
        for obj in (item, operation):
            if obj:
                release = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p))).contents[2]
                ct.WINFUNCTYPE(ct.c_ulong, ct.c_void_p)(release)(obj)
