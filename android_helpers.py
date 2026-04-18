"""Android-spezifische helpers via pyjnius.

Content URIs (content://...) müssen auf Android 11+ via ContentResolver
gelesen werden - direkter file-access funktioniert in scoped storage nicht mehr.
"""

import os

from kivy.utils import platform

ANDROID = platform == "android"


def is_content_uri(path: str) -> bool:
    return isinstance(path, str) and path.startswith("content://")


if ANDROID:
    try:
        from jnius import autoclass  # type: ignore

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Uri = autoclass("android.net.Uri")
        FileOutputStream = autoclass("java.io.FileOutputStream")
        Channels = autoclass("java.nio.channels.Channels")
        ByteBuffer = autoclass("java.nio.ByteBuffer")
    except Exception as _e:
        print(f"[Leonify] pyjnius import failed: {_e}")
        ANDROID = False


def copy_uri_to_file(uri_string: str, dest_path: str) -> bool:
    """kopiert content:// URI in eine lokale datei via ContentResolver.
    gibt True zurück bei erfolg."""
    if not ANDROID:
        return False
    in_ch = None
    out_ch = None
    in_stream = None
    out_stream = None
    try:
        context = PythonActivity.mActivity.getApplicationContext()
        resolver = context.getContentResolver()
        uri = Uri.parse(uri_string)

        in_stream = resolver.openInputStream(uri)
        if in_stream is None:
            return False
        out_stream = FileOutputStream(dest_path)

        in_ch = Channels.newChannel(in_stream)
        out_ch = out_stream.getChannel()
        buf = ByteBuffer.allocate(65536)

        while True:
            buf.clear()
            n = in_ch.read(buf)
            if n <= 0:
                break
            buf.flip()
            out_ch.write(buf)

        return True
    except Exception as e:
        print(f"[Leonify] copy_uri_to_file error: {e}")
        try:
            if os.path.exists(dest_path):
                os.remove(dest_path)
        except Exception:
            pass
        return False
    finally:
        for obj in (in_ch, out_ch, out_stream, in_stream):
            try:
                if obj is not None:
                    obj.close()
            except Exception:
                pass


def get_filename_from_uri(uri_string: str) -> str:
    """versucht den display-namen aus nem content URI zu extrahieren."""
    if not ANDROID:
        return os.path.basename(uri_string) or "media"
    try:
        context = PythonActivity.mActivity.getApplicationContext()
        resolver = context.getContentResolver()
        uri = Uri.parse(uri_string)
        cursor = resolver.query(uri, None, None, None, None)
        if cursor:
            try:
                if cursor.moveToFirst():
                    idx = cursor.getColumnIndex("_display_name")
                    if idx >= 0:
                        name = cursor.getString(idx)
                        if name:
                            return name
            finally:
                cursor.close()
    except Exception as e:
        print(f"[Leonify] get_filename_from_uri: {e}")
    return "media"
