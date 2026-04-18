"""Leonify Player Engine.

Auf Android: nativer Android MediaPlayer via pyjnius - schnell und stabil.
Auf Desktop: ffpyplayer fallback (nur für dev-testing).
"""

import random
from enum import Enum
from typing import Callable, Optional

from kivy.utils import platform

ANDROID = platform == "android"


class RepeatMode(Enum):
    OFF = "off"
    ALL = "all"
    ONE = "one"


# ---------------------------------------------------------------------------
# BACKENDS
# ---------------------------------------------------------------------------


class _AndroidBackend:
    """Native Android MediaPlayer wrapper."""

    def __init__(self):
        self.mp = None
        self._duration = 0.0
        self._MediaPlayer = None
        try:
            from jnius import autoclass  # type: ignore
            self._MediaPlayer = autoclass("android.media.MediaPlayer")
        except Exception as e:
            print(f"[Leonify] android backend init: {e}")

    def set_source(self, file_path: str) -> bool:
        self.release()
        if self._MediaPlayer is None:
            return False
        try:
            self.mp = self._MediaPlayer()
            self.mp.setDataSource(file_path)
            self.mp.prepare()
            self._duration = self.mp.getDuration() / 1000.0 if self.mp.getDuration() > 0 else 0.0
            return True
        except Exception as e:
            print(f"[Leonify] android set_source: {e}")
            self.release()
            return False

    def play(self):
        if self.mp:
            try:
                self.mp.start()
            except Exception as e:
                print(f"[Leonify] play: {e}")

    def pause(self):
        if self.mp:
            try:
                if self.mp.isPlaying():
                    self.mp.pause()
            except Exception:
                pass

    def is_playing(self) -> bool:
        if self.mp:
            try:
                return bool(self.mp.isPlaying())
            except Exception:
                return False
        return False

    def is_loaded(self) -> bool:
        return self.mp is not None

    def seek(self, seconds: float):
        if self.mp:
            try:
                self.mp.seekTo(int(max(0, seconds) * 1000))
            except Exception:
                pass

    def get_position(self) -> float:
        if self.mp:
            try:
                return self.mp.getCurrentPosition() / 1000.0
            except Exception:
                return 0.0
        return 0.0

    def get_duration(self) -> float:
        return self._duration

    def release(self):
        if self.mp:
            try:
                if self.mp.isPlaying():
                    self.mp.stop()
            except Exception:
                pass
            try:
                self.mp.reset()
            except Exception:
                pass
            try:
                self.mp.release()
            except Exception:
                pass
            self.mp = None
        self._duration = 0.0

    def has_ended(self) -> bool:
        if not self.mp:
            return False
        try:
            if self.mp.isPlaying():
                return False
            pos = self.mp.getCurrentPosition() / 1000.0
            if self._duration > 0 and pos >= self._duration - 0.3:
                return True
        except Exception:
            pass
        return False


class _DesktopBackend:
    """ffpyplayer - nur für desktop dev."""

    def __init__(self):
        self.media = None
        self._duration = 0.0

    def set_source(self, file_path: str) -> bool:
        self.release()
        try:
            from ffpyplayer.player import MediaPlayer as FFPy
            self.media = FFPy(file_path, ff_opts={"vn": True, "sn": True, "paused": False})
            return True
        except Exception as e:
            print(f"[Leonify] desktop set_source: {e}")
            self.media = None
            return False

    def play(self):
        if self.media:
            try:
                self.media.set_pause(False)
            except Exception:
                pass

    def pause(self):
        if self.media:
            try:
                self.media.set_pause(True)
            except Exception:
                pass

    def is_playing(self) -> bool:
        return self.media is not None

    def is_loaded(self) -> bool:
        return self.media is not None

    def seek(self, seconds: float):
        if self.media:
            try:
                self.media.seek(seconds, relative=False, accurate=True)
            except Exception:
                pass

    def get_position(self) -> float:
        if self.media:
            try:
                pts = self.media.get_pts()
                return float(pts) if pts else 0.0
            except Exception:
                return 0.0
        return 0.0

    def get_duration(self) -> float:
        if self.media:
            try:
                md = self.media.get_metadata() or {}
                d = md.get("duration") or 0.0
                if d:
                    self._duration = float(d)
            except Exception:
                pass
        return self._duration

    def release(self):
        if self.media:
            try:
                self.media.close_player()
            except Exception:
                pass
            self.media = None
        self._duration = 0.0

    def has_ended(self) -> bool:
        if not self.media:
            return False
        try:
            frame, val = self.media.get_frame()
            return val == "eof"
        except Exception:
            return False


def _make_backend():
    if ANDROID:
        return _AndroidBackend()
    return _DesktopBackend()


# ---------------------------------------------------------------------------
# PLAYER ENGINE
# ---------------------------------------------------------------------------


class PlayerEngine:
    def __init__(self):
        self.queue: list[dict] = []
        self.original_queue: list[dict] = []
        self.index: int = -1
        self.is_playing: bool = False
        self.shuffle: bool = False
        self.repeat: RepeatMode = RepeatMode.OFF

        self._backend = _make_backend()

        self.on_song_change: Optional[Callable[[dict], None]] = None
        self.on_state_change: Optional[Callable[[bool], None]] = None
        self.on_finish: Optional[Callable[[], None]] = None

    def set_queue(self, songs: list[dict], start_index: int = 0):
        self.original_queue = list(songs)
        self.queue = list(songs)
        if self.shuffle:
            self._shuffle_queue(preserve_current=False)
        self.index = max(0, min(start_index, len(self.queue) - 1)) if self.queue else -1
        self._play_current()

    def clear(self):
        self._backend.release()
        self.queue = []
        self.original_queue = []
        self.index = -1
        self.is_playing = False
        self._emit_state()

    def play_pause(self):
        if not self.queue:
            return
        if not self._backend.is_loaded():
            self._play_current()
            return
        if self.is_playing:
            self._backend.pause()
            self.is_playing = False
        else:
            self._backend.play()
            self.is_playing = True
        self._emit_state()

    def next(self):
        if not self.queue:
            return
        if self.repeat == RepeatMode.ONE:
            self._play_current()
            return
        if self.index + 1 < len(self.queue):
            self.index += 1
        elif self.repeat == RepeatMode.ALL:
            self.index = 0
        else:
            self._backend.release()
            self.is_playing = False
            self._emit_state()
            if self.on_finish:
                self.on_finish()
            return
        self._play_current()

    def previous(self):
        if not self.queue:
            return
        if self.get_position() > 3.0:
            self.seek(0)
            return
        if self.index > 0:
            self.index -= 1
        elif self.repeat == RepeatMode.ALL:
            self.index = len(self.queue) - 1
        else:
            self.seek(0)
            return
        self._play_current()

    def seek(self, seconds: float):
        self._backend.seek(seconds)

    def get_position(self) -> float:
        return self._backend.get_position()

    def get_duration(self) -> float:
        return self._backend.get_duration()

    def toggle_shuffle(self) -> bool:
        self.shuffle = not self.shuffle
        if self.shuffle:
            self._shuffle_queue(preserve_current=True)
        else:
            self._unshuffle_queue()
        return self.shuffle

    def cycle_repeat(self) -> RepeatMode:
        order = [RepeatMode.OFF, RepeatMode.ALL, RepeatMode.ONE]
        self.repeat = order[(order.index(self.repeat) + 1) % len(order)]
        return self.repeat

    def _shuffle_queue(self, preserve_current: bool):
        if not self.queue:
            return
        current = self.queue[self.index] if preserve_current and 0 <= self.index < len(self.queue) else None
        shuffled = list(self.queue)
        random.shuffle(shuffled)
        if current:
            shuffled.remove(current)
            shuffled.insert(0, current)
            self.index = 0
        self.queue = shuffled

    def _unshuffle_queue(self):
        if not self.queue or not self.original_queue:
            return
        current = self.queue[self.index] if 0 <= self.index < len(self.queue) else None
        self.queue = list(self.original_queue)
        if current:
            try:
                self.index = self.queue.index(current)
            except ValueError:
                self.index = 0

    def _play_current(self):
        if not self.queue or not (0 <= self.index < len(self.queue)):
            return
        song = self.queue[self.index]
        file_path = song.get("file_path")
        if not file_path:
            return
        if self._backend.set_source(file_path):
            self._backend.play()
            self.is_playing = True
            self._emit_song()
            self._emit_state()
        else:
            self.is_playing = False
            self._emit_state()

    def _emit_song(self):
        if self.on_song_change and 0 <= self.index < len(self.queue):
            self.on_song_change(self.queue[self.index])

    def _emit_state(self):
        if self.on_state_change:
            self.on_state_change(self.is_playing)

    def current_song(self) -> Optional[dict]:
        if 0 <= self.index < len(self.queue):
            return self.queue[self.index]
        return None

    def tick(self):
        """Periodisch aufrufen - checkt ob song zuende."""
        if self.is_playing and self._backend.has_ended():
            self.next()


# ---------------------------------------------------------------------------
# PREVIEW PLAYER (für import-screen - vorhören bevor man saved)
# ---------------------------------------------------------------------------


class PreviewPlayer:
    """Kleiner player zum anhören während des imports - akzeptiert content:// URIs."""

    def __init__(self):
        self.mp = None
        self._MediaPlayer = None
        self._Uri = None
        self._PythonActivity = None
        if ANDROID:
            try:
                from jnius import autoclass  # type: ignore
                self._MediaPlayer = autoclass("android.media.MediaPlayer")
                self._Uri = autoclass("android.net.Uri")
                self._PythonActivity = autoclass("org.kivy.android.PythonActivity")
            except Exception:
                pass

    def load(self, path_or_uri: str) -> bool:
        self.release()
        if not ANDROID or self._MediaPlayer is None:
            return False
        try:
            self.mp = self._MediaPlayer()
            if path_or_uri.startswith("content://"):
                ctx = self._PythonActivity.mActivity.getApplicationContext()
                uri = self._Uri.parse(path_or_uri)
                self.mp.setDataSource(ctx, uri)
            else:
                self.mp.setDataSource(path_or_uri)
            self.mp.prepare()
            return True
        except Exception as e:
            print(f"[Leonify] preview load: {e}")
            self.release()
            return False

    def toggle(self) -> bool:
        """gibt zurück: spielt jetzt? (nach dem toggle)"""
        if not self.mp:
            return False
        try:
            if self.mp.isPlaying():
                self.mp.pause()
                return False
            else:
                self.mp.start()
                return True
        except Exception:
            return False

    def is_playing(self) -> bool:
        if self.mp:
            try:
                return bool(self.mp.isPlaying())
            except Exception:
                return False
        return False

    def release(self):
        if self.mp:
            try:
                if self.mp.isPlaying():
                    self.mp.stop()
            except Exception:
                pass
            try:
                self.mp.reset()
            except Exception:
                pass
            try:
                self.mp.release()
            except Exception:
                pass
            self.mp = None
