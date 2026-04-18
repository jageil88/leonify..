"""Leonify v2 - offline music player app.

Fixes gegenüber v1:
- Android native MediaPlayer (statt lahmes ffpyplayer)
- preview-player im import-screen
- threading für file-copies (kein UI-freeze)
- einfache Popup-dialoge statt buggy MDDialog-custom
- content:// URI support für Android scoped storage
"""

import os

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import (
    BooleanProperty, NumericProperty, ObjectProperty, StringProperty,
)
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import NoTransition, Screen, ScreenManager
from kivy.uix.textinput import TextInput
from kivy.utils import platform

from kivymd.app import MDApp
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.button import MDFlatButton, MDIconButton, MDRaisedButton
from kivymd.uix.card import MDCard
from kivymd.uix.label import MDLabel
from kivymd.uix.textfield import MDTextField

import theme
from database import Database
from importer import (
    Importer, is_image, is_supported_media, guess_title_from_path,
)
from player import PlayerEngine, PreviewPlayer, RepeatMode


# ---------------------------------------------------------------------------
# safe toast (Snackbar ist manchmal buggy)
# ---------------------------------------------------------------------------


def toast(text: str):
    try:
        from kivymd.uix.snackbar import Snackbar  # type: ignore
        Snackbar(text=text, duration=2).open()
    except Exception as e:
        print(f"[toast] {text} (snackbar error: {e})")


# ---------------------------------------------------------------------------
# KV-LAYOUT
# ---------------------------------------------------------------------------


KV = """
#:import theme theme

<SongRow@MDBoxLayout>:
    orientation: "horizontal"
    size_hint_y: None
    height: dp(64)
    padding: dp(12), dp(4)
    spacing: dp(12)
    song_id: 0
    title: ""
    artist: ""
    cover_source: ""
    is_favorite: False
    on_tap_cb: None
    on_fav_cb: None
    on_menu_cb: None

    MDCard:
        size_hint: None, None
        size: dp(48), dp(48)
        radius: [dp(8)]
        md_bg_color: theme.SURFACE_ALT_RGBA
        elevation: 0
        ripple_behavior: True
        on_release: root.on_tap_cb(root.song_id) if root.on_tap_cb else None

        FitImage:
            source: root.cover_source
            radius: [dp(8)]

    BoxLayout:
        orientation: "vertical"
        padding: 0, dp(8)
        spacing: dp(2)
        on_touch_up: root.on_tap_cb(root.song_id) if (root.on_tap_cb and self.collide_point(*args[1].pos)) else None

        MDLabel:
            text: root.title
            theme_text_color: "Custom"
            text_color: theme.TEXT_RGBA
            font_style: "Subtitle1"
            shorten: True
            shorten_from: "right"

        MDLabel:
            text: root.artist if root.artist else "unknown"
            theme_text_color: "Custom"
            text_color: theme.TEXT_MUTED_RGBA
            font_style: "Caption"
            shorten: True

    MDIconButton:
        icon: "heart" if root.is_favorite else "heart-outline"
        theme_icon_color: "Custom"
        icon_color: theme.SECONDARY_RGBA if root.is_favorite else theme.TEXT_MUTED_RGBA
        on_release: root.on_fav_cb(root.song_id) if root.on_fav_cb else None

    MDIconButton:
        icon: "dots-vertical"
        theme_icon_color: "Custom"
        icon_color: theme.TEXT_MUTED_RGBA
        on_release: root.on_menu_cb(root.song_id) if root.on_menu_cb else None


<LibraryScreen>:
    name: "library"

    MDBoxLayout:
        orientation: "vertical"
        md_bg_color: theme.BG_RGBA
        padding: 0, dp(12), 0, 0

        MDBoxLayout:
            size_hint_y: None
            height: dp(48)
            padding: dp(16), 0

            MDLabel:
                text: "Leonify"
                theme_text_color: "Custom"
                text_color: theme.PRIMARY_RGBA
                font_style: "H5"
                bold: True

            Widget:

            MDIconButton:
                icon: "magnify"
                theme_icon_color: "Custom"
                icon_color: theme.TEXT_RGBA
                on_release: root.toggle_search()

        MDBoxLayout:
            id: search_box
            size_hint_y: None
            height: 0
            opacity: 0
            padding: dp(16), 0

            MDTextField:
                id: search_field
                hint_text: "suche titel / artist"
                mode: "rectangle"
                on_text: root.on_search_text(self.text)

        MDBoxLayout:
            size_hint_y: None
            height: dp(44)
            padding: dp(16), 0
            spacing: dp(8)

            MDRaisedButton:
                id: filter_all
                text: "alle"
                md_bg_color: theme.PRIMARY_RGBA
                text_color: theme.TEXT_RGBA
                on_release: root.set_filter("all")

            MDRaisedButton:
                id: filter_fav
                text: "favoriten"
                md_bg_color: theme.SURFACE_ALT_RGBA
                text_color: theme.TEXT_RGBA
                on_release: root.set_filter("favorites")

            Widget:

        ScrollView:
            do_scroll_x: False
            MDBoxLayout:
                id: songs_container
                orientation: "vertical"
                adaptive_height: True
                padding: 0, dp(4), 0, dp(120)
                spacing: dp(2)


<PlaylistsScreen>:
    name: "playlists"

    MDBoxLayout:
        orientation: "vertical"
        md_bg_color: theme.BG_RGBA
        padding: 0, dp(12), 0, 0

        MDBoxLayout:
            size_hint_y: None
            height: dp(48)
            padding: dp(16), 0

            MDLabel:
                text: "Playlists"
                theme_text_color: "Custom"
                text_color: theme.TEXT_RGBA
                font_style: "H5"
                bold: True

            Widget:

            MDIconButton:
                icon: "plus"
                theme_icon_color: "Custom"
                icon_color: theme.PRIMARY_RGBA
                on_release: root.show_create_popup()

        ScrollView:
            do_scroll_x: False
            MDBoxLayout:
                id: playlists_container
                orientation: "vertical"
                adaptive_height: True
                padding: dp(16), dp(8), dp(16), dp(120)
                spacing: dp(8)


<ImportScreen>:
    name: "import"

    ScrollView:
        do_scroll_x: False

        MDBoxLayout:
            orientation: "vertical"
            md_bg_color: theme.BG_RGBA
            padding: dp(16), dp(16), dp(16), dp(120)
            spacing: dp(14)
            adaptive_height: True

            MDLabel:
                text: "Song importieren"
                theme_text_color: "Custom"
                text_color: theme.TEXT_RGBA
                font_style: "H5"
                bold: True
                size_hint_y: None
                height: self.texture_size[1]

            MDLabel:
                text: "video/audio file picken → vorhören → titel & cover setzen → speichern"
                theme_text_color: "Custom"
                text_color: theme.TEXT_MUTED_RGBA
                font_style: "Body2"
                size_hint_y: None
                height: self.texture_size[1] + dp(4)

            MDCard:
                size_hint_y: None
                height: dp(88)
                radius: [dp(14)]
                md_bg_color: theme.SURFACE_RGBA
                elevation: 0
                padding: dp(14)
                ripple_behavior: True
                on_release: root.pick_media()

                BoxLayout:
                    orientation: "vertical"
                    spacing: dp(4)

                    MDLabel:
                        text: root.picked_media_label
                        theme_text_color: "Custom"
                        text_color: theme.TEXT_RGBA
                        font_style: "Subtitle1"
                        halign: "center"
                        shorten: True

                    MDLabel:
                        text: "tippen um file auszuwählen"
                        theme_text_color: "Custom"
                        text_color: theme.TEXT_MUTED_RGBA
                        font_style: "Caption"
                        halign: "center"

            # preview-player (wird aktiv wenn file gepickt)
            MDCard:
                id: preview_card
                size_hint_y: None
                height: 0
                opacity: 0
                radius: [dp(14)]
                md_bg_color: theme.SURFACE_RGBA
                elevation: 0
                padding: dp(12)

                BoxLayout:
                    orientation: "horizontal"
                    spacing: dp(8)

                    MDIconButton:
                        icon: "pause-circle" if root.preview_playing else "play-circle"
                        theme_icon_color: "Custom"
                        icon_color: theme.SECONDARY_RGBA
                        user_font_size: "36sp"
                        on_release: root.toggle_preview()

                    MDLabel:
                        text: "vorhören" if not root.preview_playing else "spielt ab..."
                        theme_text_color: "Custom"
                        text_color: theme.TEXT_RGBA
                        font_style: "Subtitle2"

            MDTextField:
                id: title_field
                hint_text: "titel"
                mode: "rectangle"
                text: root.title_text
                on_text: root.title_text = self.text

            MDTextField:
                id: artist_field
                hint_text: "artist (optional)"
                mode: "rectangle"
                text: root.artist_text
                on_text: root.artist_text = self.text

            MDCard:
                size_hint_y: None
                height: dp(72)
                radius: [dp(14)]
                md_bg_color: theme.SURFACE_RGBA
                elevation: 0
                padding: dp(12)
                ripple_behavior: True
                on_release: root.pick_cover()

                MDLabel:
                    text: root.picked_cover_label
                    theme_text_color: "Custom"
                    text_color: theme.TEXT_RGBA
                    font_style: "Subtitle1"
                    halign: "center"
                    shorten: True

            MDRaisedButton:
                text: "speichere..." if root.saving else "song speichern"
                disabled: root.saving
                md_bg_color: theme.PRIMARY_RGBA
                text_color: theme.TEXT_RGBA
                size_hint: 1, None
                height: dp(48)
                on_release: root.save_song()


<PlayerScreen>:
    name: "player"

    MDBoxLayout:
        orientation: "vertical"
        md_bg_color: theme.BG_RGBA
        padding: dp(16)
        spacing: dp(10)

        MDBoxLayout:
            size_hint_y: None
            height: dp(48)

            MDIconButton:
                icon: "chevron-down"
                theme_icon_color: "Custom"
                icon_color: theme.TEXT_RGBA
                on_release: root.close_player()

            Widget:

            MDIconButton:
                icon: "pencil"
                theme_icon_color: "Custom"
                icon_color: theme.TEXT_MUTED_RGBA
                on_release: root.edit_current()

        Widget:
            size_hint_y: 0.05

        MDCard:
            size_hint: None, None
            size: dp(260), dp(260)
            pos_hint: {"center_x": 0.5}
            radius: [dp(20)]
            md_bg_color: theme.SURFACE_ALT_RGBA
            elevation: 0

            FitImage:
                source: root.cover_path
                radius: [dp(20)]

        Widget:
            size_hint_y: 0.05

        MDLabel:
            text: root.song_title
            theme_text_color: "Custom"
            text_color: theme.TEXT_RGBA
            font_style: "H6"
            halign: "center"
            size_hint_y: None
            height: self.texture_size[1]
            shorten: True

        MDLabel:
            text: root.song_artist if root.song_artist else "unknown"
            theme_text_color: "Custom"
            text_color: theme.TEXT_MUTED_RGBA
            font_style: "Body2"
            halign: "center"
            size_hint_y: None
            height: self.texture_size[1]

        MDBoxLayout:
            orientation: "vertical"
            size_hint_y: None
            height: dp(40)

            MDSlider:
                id: seek_slider
                min: 0
                max: max(root.duration, 1)
                value: root.position
                hint: False
                color: theme.PRIMARY_RGBA
                on_touch_up: root.seek_from_slider(self, args[1])

            MDBoxLayout:
                size_hint_y: None
                height: dp(14)
                padding: dp(4), 0

                MDLabel:
                    text: root.format_time(root.position)
                    theme_text_color: "Custom"
                    text_color: theme.TEXT_MUTED_RGBA
                    font_style: "Caption"

                MDLabel:
                    text: root.format_time(root.duration)
                    theme_text_color: "Custom"
                    text_color: theme.TEXT_MUTED_RGBA
                    font_style: "Caption"
                    halign: "right"

        MDBoxLayout:
            size_hint_y: None
            height: dp(72)
            padding: dp(4), 0

            MDIconButton:
                icon: "shuffle-variant" if root.shuffle_on else "shuffle-disabled"
                theme_icon_color: "Custom"
                icon_color: theme.PRIMARY_RGBA if root.shuffle_on else theme.TEXT_MUTED_RGBA
                on_release: root.toggle_shuffle()

            Widget:

            MDIconButton:
                icon: "skip-previous"
                theme_icon_color: "Custom"
                icon_color: theme.TEXT_RGBA
                user_font_size: "32sp"
                on_release: root.prev_song()

            MDIconButton:
                icon: "pause-circle" if root.is_playing else "play-circle"
                theme_icon_color: "Custom"
                icon_color: theme.PRIMARY_RGBA
                user_font_size: "64sp"
                on_release: root.play_pause()

            MDIconButton:
                icon: "skip-next"
                theme_icon_color: "Custom"
                icon_color: theme.TEXT_RGBA
                user_font_size: "32sp"
                on_release: root.next_song()

            Widget:

            MDIconButton:
                icon: root.repeat_icon
                theme_icon_color: "Custom"
                icon_color: theme.PRIMARY_RGBA if root.repeat_mode != "off" else theme.TEXT_MUTED_RGBA
                on_release: root.cycle_repeat()


<MiniPlayer@MDBoxLayout>:
    size_hint_y: None
    height: dp(64)
    orientation: "horizontal"
    md_bg_color: theme.SURFACE_RGBA
    padding: dp(8)
    spacing: dp(10)
    song_title: ""
    song_artist: ""
    cover_path: ""
    is_playing: False
    on_open: None
    on_play_pause: None
    on_next: None
    on_prev: None

    MDCard:
        size_hint: None, None
        size: dp(48), dp(48)
        radius: [dp(8)]
        md_bg_color: theme.SURFACE_ALT_RGBA
        elevation: 0
        ripple_behavior: True
        on_release: root.on_open() if root.on_open else None

        FitImage:
            source: root.cover_path
            radius: [dp(8)]

    BoxLayout:
        orientation: "vertical"
        padding: 0, dp(8)

        MDLabel:
            text: root.song_title
            theme_text_color: "Custom"
            text_color: theme.TEXT_RGBA
            font_style: "Subtitle2"
            shorten: True

        MDLabel:
            text: root.song_artist if root.song_artist else ""
            theme_text_color: "Custom"
            text_color: theme.TEXT_MUTED_RGBA
            font_style: "Caption"
            shorten: True

    MDIconButton:
        icon: "skip-previous"
        theme_icon_color: "Custom"
        icon_color: theme.TEXT_RGBA
        on_release: root.on_prev() if root.on_prev else None

    MDIconButton:
        icon: "pause" if root.is_playing else "play"
        theme_icon_color: "Custom"
        icon_color: theme.PRIMARY_RGBA
        on_release: root.on_play_pause() if root.on_play_pause else None

    MDIconButton:
        icon: "skip-next"
        theme_icon_color: "Custom"
        icon_color: theme.TEXT_RGBA
        on_release: root.on_next() if root.on_next else None


<BottomNav@MDBoxLayout>:
    size_hint_y: None
    height: dp(60)
    orientation: "horizontal"
    md_bg_color: theme.SURFACE_RGBA
    padding: dp(8), 0
    active: "library"
    on_nav: None

    MDIconButton:
        icon: "music-box-multiple"
        theme_icon_color: "Custom"
        icon_color: theme.PRIMARY_RGBA if root.active == "library" else theme.TEXT_MUTED_RGBA
        user_font_size: "26sp"
        size_hint_x: 1
        on_release: root.on_nav("library") if root.on_nav else None

    MDIconButton:
        icon: "playlist-music"
        theme_icon_color: "Custom"
        icon_color: theme.PRIMARY_RGBA if root.active == "playlists" else theme.TEXT_MUTED_RGBA
        user_font_size: "26sp"
        size_hint_x: 1
        on_release: root.on_nav("playlists") if root.on_nav else None

    MDIconButton:
        icon: "plus-circle"
        theme_icon_color: "Custom"
        icon_color: theme.SECONDARY_RGBA if root.active == "import" else theme.TEXT_MUTED_RGBA
        user_font_size: "26sp"
        size_hint_x: 1
        on_release: root.on_nav("import") if root.on_nav else None
"""


# ---------------------------------------------------------------------------
# SCREENS
# ---------------------------------------------------------------------------


class LibraryScreen(Screen):
    current_filter = StringProperty("all")
    search_text = StringProperty("")
    sort_mode = StringProperty("added_desc")
    _search_visible = BooleanProperty(False)

    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app

    def on_pre_enter(self, *args):
        self.refresh()

    def refresh(self):
        from kivy.factory import Factory
        container = self.ids.songs_container
        container.clear_widgets()

        if self.current_filter == "favorites":
            songs = self.app.db.list_favorites()
            if self.search_text:
                s = self.search_text.lower()
                songs = [x for x in songs
                         if s in x["title"].lower() or s in (x.get("artist") or "").lower()]
        else:
            songs = self.app.db.list_songs(search=self.search_text, sort=self.sort_mode)

        if not songs:
            container.add_widget(MDLabel(
                text="noch keine songs\ntippe unten auf + zum importieren",
                theme_text_color="Custom",
                text_color=theme.TEXT_MUTED_RGBA,
                halign="center",
                size_hint_y=None,
                height=dp(120),
            ))
            return

        for s in songs:
            row = Factory.SongRow()
            row.song_id = s["id"]
            row.title = s["title"]
            row.artist = s.get("artist") or ""
            row.cover_source = s.get("cover_path") or ""
            row.is_favorite = bool(s.get("favorite"))
            # callbacks per closure (capture song_list)
            songs_ref = songs
            row.on_tap_cb = lambda sid, sl=songs_ref: self.play_song(sid, sl)
            row.on_fav_cb = self.toggle_fav
            row.on_menu_cb = self.open_menu
            container.add_widget(row)

    def play_song(self, song_id: int, song_list: list):
        try:
            idx = next(i for i, s in enumerate(song_list) if s["id"] == song_id)
        except StopIteration:
            return
        self.app.engine.set_queue(song_list, start_index=idx)
        self.app.db.increment_plays(song_id)
        self.app.open_player_screen()

    def toggle_fav(self, song_id: int):
        self.app.db.toggle_favorite(song_id)
        self.refresh()

    def open_menu(self, song_id: int):
        self.app.show_song_menu(song_id, on_change=self.refresh)

    def toggle_search(self):
        self._search_visible = not self._search_visible
        box = self.ids.search_box
        if self._search_visible:
            box.height = dp(64)
            box.opacity = 1
        else:
            box.height = 0
            box.opacity = 0
            self.ids.search_field.text = ""
            self.search_text = ""
            self.refresh()

    def on_search_text(self, text: str):
        self.search_text = text
        self.refresh()

    def set_filter(self, f: str):
        self.current_filter = f
        self.ids.filter_all.md_bg_color = theme.PRIMARY_RGBA if f == "all" else theme.SURFACE_ALT_RGBA
        self.ids.filter_fav.md_bg_color = theme.PRIMARY_RGBA if f == "favorites" else theme.SURFACE_ALT_RGBA
        self.refresh()


class PlaylistsScreen(Screen):
    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app

    def on_pre_enter(self, *args):
        self.refresh()

    def refresh(self):
        container = self.ids.playlists_container
        container.clear_widgets()
        playlists = self.app.db.list_playlists()

        if not playlists:
            container.add_widget(MDLabel(
                text="keine playlists\ntipp oben auf + um eine zu erstellen",
                theme_text_color="Custom",
                text_color=theme.TEXT_MUTED_RGBA,
                halign="center",
                size_hint_y=None,
                height=dp(120),
            ))
            return

        for p in playlists:
            card = MDCard(
                size_hint_y=None,
                height=dp(72),
                md_bg_color=theme.SURFACE_RGBA,
                radius=[dp(12)],
                elevation=0,
                padding=dp(16),
                ripple_behavior=True,
            )
            box = MDBoxLayout(orientation="horizontal", spacing=dp(12))

            icon = MDIconButton(
                icon="playlist-music",
                theme_icon_color="Custom",
                icon_color=theme.PRIMARY_RGBA,
                disabled=True,
            )
            texts = MDBoxLayout(orientation="vertical")
            texts.add_widget(MDLabel(
                text=p["name"],
                theme_text_color="Custom",
                text_color=theme.TEXT_RGBA,
                font_style="Subtitle1",
            ))
            texts.add_widget(MDLabel(
                text=f"{p['song_count']} songs",
                theme_text_color="Custom",
                text_color=theme.TEXT_MUTED_RGBA,
                font_style="Caption",
            ))
            delete_btn = MDIconButton(
                icon="delete-outline",
                theme_icon_color="Custom",
                icon_color=theme.TEXT_MUTED_RGBA,
            )
            delete_btn.bind(on_release=lambda _, pid=p["id"], pn=p["name"]: self.confirm_delete(pid, pn))

            box.add_widget(icon)
            box.add_widget(texts)
            box.add_widget(delete_btn)
            card.add_widget(box)

            card.bind(on_release=lambda _, pid=p["id"]: self.open_playlist(pid))
            container.add_widget(card)

    def show_create_popup(self):
        """Einfacher Popup-dialog mit Kivy's TextInput - stabiler als MDDialog custom."""
        content = BoxLayout(orientation="vertical", spacing=dp(12), padding=dp(16))
        ti = TextInput(
            hint_text="playlist-name",
            multiline=False,
            size_hint_y=None,
            height=dp(40),
            background_color=(1, 1, 1, 1),
            foreground_color=(0, 0, 0, 1),
            padding=[dp(10), dp(8)],
        )
        btn_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44), spacing=dp(8))

        popup = Popup(
            title="neue playlist",
            content=content,
            size_hint=(0.85, None),
            height=dp(200),
            separator_color=theme.PRIMARY_RGBA,
            background_color=theme.SURFACE_RGBA,
        )

        def do_create(_):
            name = ti.text.strip()
            if not name:
                toast("name darf nicht leer sein")
                return
            self.app.db.create_playlist(name)
            popup.dismiss()
            self.refresh()
            toast(f"'{name}' erstellt")

        cancel = MDFlatButton(text="abbrechen", on_release=lambda _: popup.dismiss())
        create = MDRaisedButton(text="erstellen", md_bg_color=theme.PRIMARY_RGBA, on_release=do_create)
        btn_row.add_widget(cancel)
        btn_row.add_widget(create)

        content.add_widget(ti)
        content.add_widget(btn_row)

        popup.open()
        Clock.schedule_once(lambda _: setattr(ti, "focus", True), 0.2)

    def confirm_delete(self, playlist_id: int, name: str):
        self.app.show_confirm(
            title="playlist löschen?",
            message=f"'{name}' wird entfernt.\n(songs bleiben in der library)",
            action_label="löschen",
            action_color=theme.DANGER_RGBA,
            on_confirm=lambda: self._do_delete(playlist_id),
        )

    def _do_delete(self, playlist_id: int):
        self.app.db.delete_playlist(playlist_id)
        self.refresh()

    def open_playlist(self, playlist_id: int):
        songs = self.app.db.playlist_songs(playlist_id)
        if not songs:
            toast("playlist ist leer - füg songs im song-menü hinzu")
            return
        self.app.engine.set_queue(songs, start_index=0)
        self.app.open_player_screen()


class ImportScreen(Screen):
    picked_media_path = StringProperty("")
    picked_cover_path = StringProperty("")
    picked_media_label = StringProperty("kein file ausgewählt")
    picked_cover_label = StringProperty("cover wählen (optional)")
    title_text = StringProperty("")
    artist_text = StringProperty("")
    saving = BooleanProperty(False)
    preview_playing = BooleanProperty(False)

    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        self.preview = PreviewPlayer()

    def on_leave(self, *args):
        self.preview.release()
        self.preview_playing = False

    # -------- picking --------

    def pick_media(self):
        self.app.pick_file(
            file_type="media",
            callback=self._on_media_picked,
        )

    def _on_media_picked(self, path: str):
        if not path or not is_supported_media(path):
            toast("unsupported file")
            return
        self.picked_media_path = path
        fname = os.path.basename(path) if not path.startswith("content://") else "video/audio"
        self.picked_media_label = f"✓ {fname[:40]}" if fname else "✓ datei ausgewählt"
        if not self.title_text:
            self.title_text = guess_title_from_path(path)
        # preview player laden
        self.preview.release()
        self.preview_playing = False
        if self.preview.load(path):
            self._show_preview()
        else:
            self._hide_preview()

    def pick_cover(self):
        self.app.pick_file(
            file_type="image",
            callback=self._on_cover_picked,
        )

    def _on_cover_picked(self, path: str):
        if not path or not is_image(path):
            toast("bitte ein bild auswählen")
            return
        self.picked_cover_path = path
        fname = os.path.basename(path) if not path.startswith("content://") else "cover"
        self.picked_cover_label = f"✓ {fname[:30]}"

    # -------- preview --------

    def _show_preview(self):
        card = self.ids.preview_card
        card.height = dp(60)
        card.opacity = 1

    def _hide_preview(self):
        card = self.ids.preview_card
        card.height = 0
        card.opacity = 0

    def toggle_preview(self):
        now_playing = self.preview.toggle()
        self.preview_playing = now_playing

    # -------- save --------

    def save_song(self):
        if not self.picked_media_path:
            toast("erst video/audio file auswählen")
            return
        if not self.title_text.strip():
            toast("titel darf nicht leer sein")
            return
        if self.saving:
            return

        # preview stoppen damit file nicht gelockt ist
        self.preview.release()
        self.preview_playing = False

        self.saving = True
        title = self.title_text.strip()
        artist = self.artist_text.strip()
        media_src = self.picked_media_path
        cover_src = self.picked_cover_path

        def on_cover_done(cover_copy):
            self._finalize_save(title, artist, self._media_copy, cover_copy or "")

        def on_media_done(media_copy):
            if not media_copy:
                self.saving = False
                toast("media-import fehlgeschlagen")
                return
            self._media_copy = media_copy
            if cover_src:
                self.app.importer.copy_cover_async(cover_src, on_cover_done)
            else:
                self._finalize_save(title, artist, media_copy, "")

        self.app.importer.copy_media_async(media_src, on_media_done)

    def _finalize_save(self, title, artist, media_path, cover_path):
        try:
            self.app.db.add_song(
                title=title, artist=artist,
                file_path=media_path, cover_path=cover_path,
                duration=0,  # kein blocking probe, wird beim playback gesetzt
            )
            toast(f"'{title}' gespeichert ♥")
        except Exception as e:
            toast(f"db-fehler: {e}")
            print(f"[Leonify] save error: {e}")
        finally:
            self.saving = False
            # reset form
            self.picked_media_path = ""
            self.picked_cover_path = ""
            self.picked_media_label = "kein file ausgewählt"
            self.picked_cover_label = "cover wählen (optional)"
            self.title_text = ""
            self.artist_text = ""
            self._hide_preview()
            # zurück zur library
            Clock.schedule_once(lambda _: self.app.go_to("library"), 0.4)


class PlayerScreen(Screen):
    song_title = StringProperty("")
    song_artist = StringProperty("")
    cover_path = StringProperty("")
    is_playing = BooleanProperty(False)
    position = NumericProperty(0)
    duration = NumericProperty(0)
    shuffle_on = BooleanProperty(False)
    repeat_mode = StringProperty("off")
    repeat_icon = StringProperty("repeat-off")
    _seeking = BooleanProperty(False)

    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        self._tick_event = None

    def on_enter(self, *args):
        self._refresh_from_engine()
        if not self._tick_event:
            self._tick_event = Clock.schedule_interval(self._tick, 0.5)

    def on_leave(self, *args):
        if self._tick_event:
            self._tick_event.cancel()
            self._tick_event = None

    def _refresh_from_engine(self):
        song = self.app.engine.current_song()
        if song:
            self.song_title = song.get("title", "")
            self.song_artist = song.get("artist") or ""
            self.cover_path = song.get("cover_path") or ""
        self.is_playing = self.app.engine.is_playing
        self.shuffle_on = self.app.engine.shuffle
        self.repeat_mode = self.app.engine.repeat.value
        self.repeat_icon = {
            "off": "repeat-off", "all": "repeat", "one": "repeat-once"
        }[self.repeat_mode]
        self.duration = self.app.engine.get_duration()

    def _tick(self, _dt):
        self.app.engine.tick()
        if not self._seeking:
            self.position = self.app.engine.get_position()
        if self.duration <= 0:
            self.duration = self.app.engine.get_duration()
        self.is_playing = self.app.engine.is_playing

    def play_pause(self):
        self.app.engine.play_pause()
        self.is_playing = self.app.engine.is_playing

    def next_song(self):
        self.app.engine.next()
        self._refresh_from_engine()

    def prev_song(self):
        self.app.engine.previous()
        self._refresh_from_engine()

    def toggle_shuffle(self):
        self.shuffle_on = self.app.engine.toggle_shuffle()

    def cycle_repeat(self):
        mode = self.app.engine.cycle_repeat()
        self.repeat_mode = mode.value
        self.repeat_icon = {
            RepeatMode.OFF: "repeat-off",
            RepeatMode.ALL: "repeat",
            RepeatMode.ONE: "repeat-once",
        }[mode]

    def seek_from_slider(self, slider, touch):
        if slider.collide_point(*touch.pos):
            self._seeking = True
            target = float(slider.value)
            self.app.engine.seek(target)
            self.position = target
            Clock.schedule_once(lambda _: setattr(self, "_seeking", False), 0.3)

    def format_time(self, seconds: float) -> str:
        s = int(max(0, seconds))
        m, s = divmod(s, 60)
        return f"{m}:{s:02d}"

    def close_player(self):
        self.app.go_to("library")

    def edit_current(self):
        song = self.app.engine.current_song()
        if song:
            self.app.show_edit_popup(song["id"])


# ---------------------------------------------------------------------------
# APP
# ---------------------------------------------------------------------------


class LeonifyApp(MDApp):

    def build(self):
        self.title = "Leonify"
        self.theme_cls.theme_style = "Dark"
        self.theme_cls.primary_palette = "DeepPurple"

        Builder.load_string(KV)

        Window.clearcolor = theme.BG_RGBA
        if platform != "android":
            Window.size = (400, 780)

        # storage
        storage = self._storage_path()
        self.db = Database(os.path.join(storage, "leonify.db"))
        self.importer = Importer(
            media_dir=os.path.join(storage, "media"),
            covers_dir=os.path.join(storage, "covers"),
        )

        # engine
        self.engine = PlayerEngine()
        self.engine.on_song_change = self._on_song_change
        self.engine.on_state_change = self._on_state_change

        # layout
        root = MDBoxLayout(orientation="vertical", md_bg_color=theme.BG_RGBA)

        self.sm = ScreenManager(transition=NoTransition())
        self.library_screen = LibraryScreen(app=self)
        self.playlists_screen = PlaylistsScreen(app=self)
        self.import_screen = ImportScreen(app=self)
        self.player_screen = PlayerScreen(app=self)
        self.sm.add_widget(self.library_screen)
        self.sm.add_widget(self.playlists_screen)
        self.sm.add_widget(self.import_screen)
        self.sm.add_widget(self.player_screen)

        # mini player + bottom nav
        from kivy.factory import Factory
        self.mini_player = Factory.MiniPlayer()
        self.mini_player.opacity = 0
        self.mini_player.height = 0
        self.mini_player.on_open = self.open_player_screen
        self.mini_player.on_play_pause = self._mini_play_pause
        self.mini_player.on_next = lambda: self.engine.next()
        self.mini_player.on_prev = lambda: self.engine.previous()

        self.bottom_nav = Factory.BottomNav()
        self.bottom_nav.on_nav = self.go_to

        root.add_widget(self.sm)
        root.add_widget(self.mini_player)
        root.add_widget(self.bottom_nav)

        if platform == "android":
            Clock.schedule_once(lambda _: self._request_android_perms(), 0.5)

        return root

    def _mini_play_pause(self):
        self.engine.play_pause()

    def _storage_path(self) -> str:
        if platform == "android":
            try:
                from android.storage import app_storage_path  # type: ignore
                return app_storage_path()
            except Exception:
                pass
        return os.path.expanduser("~/.leonify")

    def _request_android_perms(self):
        try:
            from android.permissions import Permission, request_permissions  # type: ignore
            request_permissions([
                Permission.READ_EXTERNAL_STORAGE,
                Permission.READ_MEDIA_AUDIO,
                Permission.READ_MEDIA_VIDEO,
                Permission.READ_MEDIA_IMAGES,
            ])
        except Exception as e:
            print(f"[Leonify] permissions: {e}")

    # -------- navigation --------

    def go_to(self, name: str):
        self.sm.current = name
        self.bottom_nav.active = name
        if name == "player":
            self._hide_mini_player()
        elif self.engine.current_song():
            self._show_mini_player()

    def open_player_screen(self):
        self.go_to("player")

    # -------- engine callbacks --------

    def _on_song_change(self, song: dict):
        self.mini_player.song_title = song.get("title", "")
        self.mini_player.song_artist = song.get("artist") or ""
        self.mini_player.cover_path = song.get("cover_path") or ""
        if self.sm.current != "player":
            self._show_mini_player()

    def _on_state_change(self, is_playing: bool):
        self.mini_player.is_playing = is_playing

    def _show_mini_player(self):
        self.mini_player.height = dp(64)
        self.mini_player.opacity = 1

    def _hide_mini_player(self):
        self.mini_player.height = 0
        self.mini_player.opacity = 0

    # -------- popup helpers --------

    def show_confirm(self, title: str, message: str, action_label: str,
                     action_color, on_confirm):
        content = BoxLayout(orientation="vertical", spacing=dp(12), padding=dp(16))
        lbl = MDLabel(
            text=message,
            theme_text_color="Custom",
            text_color=theme.TEXT_RGBA,
            halign="left",
        )
        btns = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44), spacing=dp(8))

        popup = Popup(
            title=title, content=content,
            size_hint=(0.85, None), height=dp(200),
            separator_color=theme.PRIMARY_RGBA,
            background_color=theme.SURFACE_RGBA,
        )

        cancel = MDFlatButton(text="abbrechen", on_release=lambda _: popup.dismiss())
        confirm = MDRaisedButton(
            text=action_label, md_bg_color=action_color,
            on_release=lambda _: (popup.dismiss(), on_confirm())
        )
        btns.add_widget(cancel)
        btns.add_widget(confirm)

        content.add_widget(lbl)
        content.add_widget(btns)
        popup.open()

    def show_song_menu(self, song_id: int, on_change=None):
        song = self.db.get_song(song_id)
        if not song:
            return

        content = BoxLayout(orientation="vertical", spacing=dp(4), padding=dp(8))
        popup = Popup(
            title=song["title"][:30],
            content=content,
            size_hint=(0.8, None), height=dp(240),
            separator_color=theme.PRIMARY_RGBA,
            background_color=theme.SURFACE_RGBA,
        )

        def edit(_):
            popup.dismiss()
            self.show_edit_popup(song_id, on_change=on_change)

        def add_pl(_):
            popup.dismiss()
            self.show_add_to_playlist(song_id)

        def delete(_):
            popup.dismiss()
            self.show_confirm(
                title="song löschen?",
                message=f"'{song['title']}' wird entfernt.",
                action_label="löschen",
                action_color=theme.DANGER_RGBA,
                on_confirm=lambda: self._do_delete_song(song_id, on_change),
            )

        for text, cb in [("bearbeiten", edit), ("zu playlist hinzufügen", add_pl), ("löschen", delete)]:
            btn = MDFlatButton(
                text=text, size_hint=(1, None), height=dp(48),
                theme_text_color="Custom", text_color=theme.TEXT_RGBA,
                on_release=cb,
            )
            content.add_widget(btn)
        content.add_widget(MDFlatButton(
            text="schließen", size_hint=(1, None), height=dp(36),
            theme_text_color="Custom", text_color=theme.TEXT_MUTED_RGBA,
            on_release=lambda _: popup.dismiss(),
        ))

        popup.open()

    def _do_delete_song(self, song_id, on_change):
        song = self.db.get_song(song_id)
        if song:
            self.importer.delete_file(song.get("file_path", ""))
            if song.get("cover_path"):
                self.importer.delete_file(song["cover_path"])
        self.db.delete_song(song_id)
        toast("gelöscht")
        if on_change:
            on_change()

    def show_edit_popup(self, song_id: int, on_change=None):
        song = self.db.get_song(song_id)
        if not song:
            return

        content = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(16))
        ti_title = TextInput(
            text=song["title"], multiline=False,
            size_hint_y=None, height=dp(40),
            background_color=(1, 1, 1, 1), foreground_color=(0, 0, 0, 1),
            padding=[dp(10), dp(8)],
        )
        ti_artist = TextInput(
            text=song.get("artist") or "", multiline=False, hint_text="artist",
            size_hint_y=None, height=dp(40),
            background_color=(1, 1, 1, 1), foreground_color=(0, 0, 0, 1),
            padding=[dp(10), dp(8)],
        )
        new_cover = {"path": ""}
        cover_btn = MDRaisedButton(
            text="cover ändern (optional)",
            md_bg_color=theme.SURFACE_ALT_RGBA, text_color=theme.TEXT_RGBA,
            size_hint_y=None, height=dp(40),
        )

        popup = Popup(
            title="song bearbeiten", content=content,
            size_hint=(0.9, None), height=dp(340),
            separator_color=theme.PRIMARY_RGBA,
            background_color=theme.SURFACE_RGBA,
        )

        def pick_cover(_):
            def on_picked(p):
                if p and is_image(p):
                    new_cover["path"] = p
                    cover_btn.text = "✓ cover gewählt"
            self.pick_file(file_type="image", callback=on_picked)
        cover_btn.bind(on_release=pick_cover)

        def do_save(_):
            cover_path_to_save = None
            if new_cover["path"]:
                # async copy
                def on_done(c):
                    if c:
                        self.db.update_song(song_id, cover_path=c)
                        if on_change:
                            on_change()
                self.importer.copy_cover_async(new_cover["path"], on_done)
            self.db.update_song(
                song_id,
                title=ti_title.text.strip() or song["title"],
                artist=ti_artist.text.strip(),
            )
            popup.dismiss()
            toast("gespeichert")
            if on_change:
                on_change()

        btns = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44), spacing=dp(8))
        btns.add_widget(MDFlatButton(text="abbrechen", on_release=lambda _: popup.dismiss()))
        btns.add_widget(MDRaisedButton(text="speichern", md_bg_color=theme.PRIMARY_RGBA, on_release=do_save))

        content.add_widget(ti_title)
        content.add_widget(ti_artist)
        content.add_widget(cover_btn)
        content.add_widget(btns)

        popup.open()

    def show_add_to_playlist(self, song_id: int):
        playlists = self.db.list_playlists()
        if not playlists:
            toast("keine playlists - erstell erstmal eine")
            return

        content = BoxLayout(orientation="vertical", spacing=dp(4), padding=dp(8))
        popup = Popup(
            title="zu playlist hinzufügen", content=content,
            size_hint=(0.85, None), height=dp(min(60 * len(playlists) + 100, 500)),
            separator_color=theme.PRIMARY_RGBA,
            background_color=theme.SURFACE_RGBA,
        )

        for p in playlists:
            def make_add(pid=p["id"], pname=p["name"]):
                def _add(_):
                    self.db.add_to_playlist(pid, song_id)
                    popup.dismiss()
                    toast(f"zu '{pname}' hinzugefügt")
                return _add
            btn = MDFlatButton(
                text=p["name"], size_hint=(1, None), height=dp(44),
                theme_text_color="Custom", text_color=theme.TEXT_RGBA,
                on_release=make_add(),
            )
            content.add_widget(btn)
        content.add_widget(MDFlatButton(
            text="abbrechen", size_hint=(1, None), height=dp(36),
            theme_text_color="Custom", text_color=theme.TEXT_MUTED_RGBA,
            on_release=lambda _: popup.dismiss(),
        ))

        popup.open()

    # -------- file picker --------

    def pick_file(self, file_type: str, callback):
        """File picker. Gibt entweder echten path ODER content:// URI zurück."""
        try:
            from plyer import filechooser  # type: ignore

            def on_sel(selection):
                if selection:
                    path = selection[0]
                    Clock.schedule_once(lambda _dt: callback(path), 0)

            if file_type == "image":
                filechooser.open_file(on_selection=on_sel)
            else:
                filechooser.open_file(on_selection=on_sel)
        except Exception as e:
            print(f"[Leonify] filechooser error: {e}")
            toast(f"filechooser nicht verfügbar: {e}")


if __name__ == "__main__":
    LeonifyApp().run()
