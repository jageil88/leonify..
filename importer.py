"""Leonify Importer - kopiert files mit threading + content URI support."""

import os
import shutil
import threading
import uuid
from typing import Callable, Optional

from kivy.clock import Clock

import android_helpers

AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac", ".wma"}
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".3gp", ".flv", ".ts"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def _is_supported_ext(path: str, allowed: set) -> bool:
    ext = os.path.splitext(path)[1].lower()
    # leere extensions sind bei content URIs normal - wir trusten dem picker
    return ext in allowed or ext == ""


def is_supported_media(path: str) -> bool:
    if android_helpers.is_content_uri(path):
        return True
    return _is_supported_ext(path, AUDIO_EXTS | VIDEO_EXTS)


def is_image(path: str) -> bool:
    if android_helpers.is_content_uri(path):
        return True
    return _is_supported_ext(path, IMAGE_EXTS)


def guess_title_from_path(path: str) -> str:
    if android_helpers.is_content_uri(path):
        name = android_helpers.get_filename_from_uri(path)
    else:
        name = os.path.basename(path)
    name = os.path.splitext(name)[0]
    return name.replace("_", " ").strip() or "untitled"


class Importer:
    def __init__(self, media_dir: str, covers_dir: str):
        self.media_dir = media_dir
        self.covers_dir = covers_dir
        os.makedirs(media_dir, exist_ok=True)
        os.makedirs(covers_dir, exist_ok=True)

    def _unique_path(self, directory: str, src_name: str, fallback_ext: str) -> str:
        ext = os.path.splitext(src_name)[1].lower()
        if not ext:
            ext = fallback_ext
        return os.path.join(directory, f"{uuid.uuid4().hex}{ext}")

    def copy_media_async(self, src: str, on_done: Callable[[Optional[str]], None]):
        def worker():
            result = self._copy_sync(src, self.media_dir, fallback_ext=".mp4")
            Clock.schedule_once(lambda _dt: on_done(result), 0)
        threading.Thread(target=worker, daemon=True).start()

    def copy_cover_async(self, src: str, on_done: Callable[[Optional[str]], None]):
        def worker():
            result = self._copy_sync(src, self.covers_dir, fallback_ext=".jpg")
            Clock.schedule_once(lambda _dt: on_done(result), 0)
        threading.Thread(target=worker, daemon=True).start()

    def _copy_sync(self, src: str, directory: str, fallback_ext: str) -> Optional[str]:
        if android_helpers.is_content_uri(src):
            original_name = android_helpers.get_filename_from_uri(src)
            dest = self._unique_path(directory, original_name, fallback_ext=fallback_ext)
            if android_helpers.copy_uri_to_file(src, dest):
                return dest
            return None

        if not os.path.exists(src):
            return None
        dest = self._unique_path(directory, src, fallback_ext=fallback_ext)
        try:
            shutil.copy2(src, dest)
            return dest
        except Exception as e:
            print(f"[Leonify] copy error: {e}")
            return None

    def delete_file(self, path: str):
        if not path:
            return
        if android_helpers.is_content_uri(path):
            return
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass
