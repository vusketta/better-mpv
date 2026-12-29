"""Offline anime lookup regressions. Use synthetic metadata; never open a browser."""
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from PySide6.QtTest import QTest

import anilist
import anime_titles
import card_links
from tmdb import MetadataService, ProviderError
from ui_fixture import WindowTests


RU = "Север & звёзды"
EN = "Northern Stars: A+B"
JA = "星の庭"


class AnimeTitleTests(unittest.TestCase):
    def test_explicit_alias_country_order_and_identity(self):
        def row(lang, country, name):
            return dict(iso_639_1=lang, iso_3166_1=country, data={"name": name})
        details = dict(id=45, original_language="ja", original_name=JA, translations=dict(id=45, translations=[
            row("en", "GB", "Northern Sky"), row("ru", "RU", RU), row("en", "US", EN),
            row("ru", "KZ", "Иное имя"), row("ja", "JP", JA), row("en", "US", JA)]))
        self.assertEqual(anime_titles.translations(details, "tv", 45), ({"en": EN, "ru": RU}, True))
        self.assertEqual(anime_titles.translations(details, "tv", 46), ({}, False))
        echoed = dict(details, translations={"translations":[row("ru","RU",EN), row("ru","KZ",RU)]})
        self.assertEqual(anime_titles.translations(echoed,"tv",45), ({"ru":RU},True))
        self.assertEqual(anime_titles.translations(dict(original_language="ru", original_name=RU), "tv", 45),
                         ({"ru": RU}, False))
        details["translations"]["translations"] = [row("ru","RU",JA), row("en","US",JA)]
        self.assertEqual(anime_titles.translations(details, "tv", 45), ({}, True))

    def test_script_fallback_and_native_only(self):
        view = dict(kind="anime", folder=JA, originalTitle=JA, displayTitle=RU, searchTitles={"en": JA, "ru": JA})
        self.assertEqual(card_links.search_query(view, "piratebay", bound={"english": EN}), (EN, ""))
        self.assertEqual(card_links.search_query(view, "rutracker"), (RU, ""))
        echoed = dict(view, searchTitles={"ru":JA+" S2", "en":"Re:"+JA+" Season 2"}, searchAliases=[RU,EN])
        self.assertEqual(card_links.search_query(echoed, "piratebay"), (EN, ""))
        self.assertEqual(card_links.search_query(echoed, "rutracker"), (RU, ""))
        self.assertEqual(card_links.search_query(dict(view, searchTitles={"ru":EN}), "rutracker"), (RU,""))
        self.assertEqual(card_links.search_query(dict(view, displayTitle=JA), "piratebay", bound={"romaji": "Hoshi no Niwa"}),
                         ("Hoshi no Niwa", ""))
        self.assertEqual(card_links.search_query(dict(view, displayTitle=JA), "rutracker"), ("", "empty"))
        self.assertEqual(card_links.search_query(dict(view, displayTitle=EN), "rutracker"), (EN, "alternate"))
        self.assertEqual(card_links.search_query(dict(view, displayTitle="C:/Private/Media"), "piratebay"), ("", "empty"))
        self.assertEqual(card_links.search_query(dict(view, displayTitle=RU+" / "+EN), "piratebay"), (EN, ""))
        self.assertEqual(card_links.search_query(dict(view, searchTitles={"ru":EN}, searchAliases=[RU]), "rutracker"),
                         (RU, ""))
        self.assertEqual(card_links.search_query(dict(view, displayTitle=EN, searchTitles={"ru":EN}, folder=RU+" / "+EN),
                                               "rutracker"), (RU, ""))
        for lang in ("ru", "en"):
            country = "rutracker" if lang == "ru" else "piratebay"
            self.assertEqual(card_links.search_query(dict(view, searchTitles={lang: "86"}), country), ("86", ""))
            self.assertEqual(card_links.search_query(dict(kind="anime", folder="86"), country), ("86", ""))

    def test_old_cache_migrates_in_background_once_and_remembers_both_languages(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = MetadataService({"control_dir": tmp})
            show = dict(id="manual:pick-tv-45", kind="anime", folder=JA, manual=True)
            key = service.cache_key(show)
            service._meta["shows"][key] = dict(tmdb_id=45, title=JA, status="Ended", updated=time.time())
            service._token = lambda: "test"
            details = dict(id=45, name=JA, original_name=JA, status="Ended", translations=dict(id=45, translations=[
                dict(iso_639_1="en", iso_3166_1="US", data={"name": EN}),
                dict(iso_639_1="ru", iso_3166_1="RU", data={"name": RU})]))
            self.assertTrue(service.needs_refresh(show))
            self.assertFalse(service.needs_refresh(dict(show, kind="series")))
            with patch("tmdb.http_json", return_value=details) as http:
                self.assertTrue(service.prefetch([show, show]))
                deadline = time.monotonic() + 3
                while (service.is_fetching() or service._pending_writes) and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertFalse(service.prefetch([show]))
                self.assertEqual(http.call_count, 1)
                url = urlsplit(http.call_args.args[0])
                self.assertEqual(url.path, "/3/tv/45")
                self.assertEqual(parse_qs(url.query)["append_to_response"], ["translations,content_ratings"])
            service = MetadataService({"control_dir": tmp})
            with patch("tmdb.http_json", side_effect=AssertionError("unexpected network")):
                for ui in ("ru", "en"):
                    service.set_language(ui)
                    self.assertEqual(service.cached(show)["search_titles"], {"ru": RU, "en": EN})

    def test_rejected_translation_expansion_preserves_normal_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = MetadataService({"control_dir":tmp, "language":"en"})
            details = {"id":45,"name":EN}
            with patch("tmdb.http_json", side_effect=[ProviderError("JSON response too large"),details]) as http:
                self.assertEqual(svc._fetch_details(45,"test","tv",translations=True), details)
                urls = [call.args[0] for call in http.call_args_list]
                self.assertIn("append_to_response",urls[0])
                self.assertNotIn("append_to_response",urls[1])
            with patch("tmdb.http_json", side_effect=ProviderError("HTTP 429")) as http:
                self.assertIsNone(svc._fetch_details(45,"test","tv",translations=True))
                self.assertEqual(http.call_count,1)

    def test_partial_response_retries_with_backoff_but_empty_translation_list_is_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = MetadataService({"control_dir":tmp})
            svc._token = lambda: "test"
            show = dict(id="manual:pick-tv-45", kind="anime", folder=JA, manual=True)
            key = svc.cache_key(show)
            svc._meta["shows"][key] = dict(tmdb_id=45, title=JA, search_titles={"ru": RU}, status="Ended", updated=time.time())
            details = dict(id=45, name=JA, original_name=JA, status="Ended")
            with patch("tmdb.http_json", return_value=details):
                result = svc.ensure_show(show, force=True)
            self.assertEqual(result["search_titles"], {"ru": RU})
            self.assertFalse(svc.needs_refresh(show))
            self.assertTrue(svc.needs_refresh(show, time.time()+86401))
            with patch("tmdb.http_json", return_value=dict(details, translations={"id":45,"translations":[]})):
                result = svc.ensure_show(show, force=True)
            self.assertEqual(result["search_titles"], {})
            self.assertFalse(svc.needs_refresh(show, time.time()+86401))

    def test_rebound_id_ignores_stale_locale_and_wrong_media_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = MetadataService({"control_dir":tmp})
            show = dict(kind="anime", folder="Shared name")
            key = svc.cache_key(show)
            same = dict(tmdb_id=77, media_type="tv", title=RU, search_titles={"ru": RU})
            stale = dict(tmdb_id=22, media_type="tv", title="Wrong title", search_titles={"en": "Wrong title"})
            svc._meta["shows"].update({key:same,"en:"+key:stale})
            svc._overrides[key] = dict(tmdb_id=77, title="Personal label")
            svc.set_language("en")
            selected = svc.cached(show)
            self.assertEqual(selected["title"], "Personal label")
            self.assertEqual(selected["search_titles"], {"ru": RU})
            self.assertNotIn("Wrong title", selected["search_aliases"])
            svc._meta["shows"]["en:"+key] = dict(stale, tmdb_id=77, media_type="movie")
            self.assertEqual(svc.cached(show)["search_titles"], {"ru": RU})
            svc._meta["shows"]["en:"+key] = dict(stale, tmdb_id=77, title=EN, search_titles={"en": EN})
            self.assertEqual(svc.cached(show)["search_titles"], {"ru": RU, "en": EN})
            self.assertNotIn("Personal label", svc.cached(show)["search_aliases"])

            def unbind_while_fetching(*_):
                svc._overrides.pop(key)
                svc._meta["shows"].clear()
                return same
            with patch.object(svc, "_fetch_metadata", side_effect=unbind_while_fetching):
                self.assertIsNone(svc.ensure_show(show, force=True))
                self.assertIsNone(svc.cached(show))

    def test_two_manual_picks_with_same_label_have_separate_verified_titles(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = MetadataService({"control_dir":tmp})
            left, right = [dict(kind="anime", folder=JA, manual=True, id=f"manual:pick-tv-{i}") for i in (84,85)]
            for show, ref, en in ((left,84,EN),(right,85,"A Different Series")):
                svc._meta["shows"][svc.cache_key(show)] = dict(tmdb_id=ref, title=JA, search_titles={"en":en})
            self.assertEqual(svc.cached(left)["search_titles"]["en"], EN)
            self.assertEqual(svc.cached(right)["search_titles"]["en"], "A Different Series")

    def test_partial_anilist_refresh_keeps_only_titles_of_bound_id(self):
        journal = Mock()
        app = SimpleNamespace(_closing=False, features={"online":True}, animeIds=lambda:{84,85}, journal=journal)
        client = SimpleNamespace(app=app, generation=1, cache={"84":{"titles":{"english":EN}, "times":{}},
                                 "85":{"titles":{"english":"Unrelated"}, "times":{}}},
                                 failed=set(), retry_at={}, attempts={}, changed=Mock(), statusChanged=Mock(), pump=lambda:None)
        anilist.Client.finish(client, (1,84,None,({}, "", {"romaji":"Hoshi no Niwa"}),0))
        result = journal.save.call_args.args[1]
        self.assertEqual(result["84"]["titles"], {"english":EN, "romaji":"Hoshi no Niwa"})
        self.assertEqual(result["85"]["titles"], {"english":"Unrelated"})

    def test_verified_anilist_binding_supplies_english_and_romaji(self):
        media = dict(id=84, title=dict(english=EN, romaji="Hoshi no Niwa"), airingSchedule={"nodes":[]})
        with patch("anilist.request", return_value={"Media": media}):
            self.assertEqual(anilist.schedule(84, include_titles=True)[2], {"english":EN, "romaji":"Hoshi no Niwa"})
            with self.assertRaises(ValueError):
                anilist.schedule(85, include_titles=True)


class AnimeSearchWindowTests(WindowTests):
    def test_card_details_current_languages_and_manual_override(self):
        app = self.app
        key = app.addPick("anime", JA, "https://www.themoviedb.org/tv/45", False)
        self.assertEqual(key, "manual:pick-tv-45")
        raw = app._built_by_id[key]
        cache_key = app.tmdb.cache_key(raw)
        app.tmdb._meta["shows"][cache_key] = dict(tmdb_id=45, title=JA, original_title=JA, media_type="tv",
                                                search_titles={"ru":RU, "en":EN}, updated=time.time())
        app._rebuild_views_only()
        with patch("tmdb.http_json", side_effect=AssertionError("no fetch on click")), patch("links.open_url",return_value=True) as opened:
            for ui, size in (("ru",(1020,700)),("en",(1400,900))):
                app.setLanguage(ui)
                self.window.resize(*size)
                app.navigate("anime")
                app.setSearch(JA)
                QTest.qWait(70)
                for provider, field, expected in (("rutracker","nm",RU),("piratebay","q",EN)):
                    app.setDownloadSource(provider)
                    icon = self.find("objectName", "card-download-"+key)
                    self.click(icon)
                    self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {field:[expected]})
                app.openShow(key)
                QTest.qWait(60)
                self.click(self.find("objectName","showExternalSearch"))
                self.click(self.find("text","RuTracker"))
                self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {"nm":[RU]})
                self.click(self.find("objectName","showExternalSearch"))
                self.click(self.find("text","The Pirate Bay"))
                self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {"q":[EN]})
                app._player_view["current"] = {"showId":key,"inLibrary":True,"showTitle":JA}
                app.openTrackerForCurrent()
                self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {"nm":[RU]})
                app.openPirateBayForCurrent()
                self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {"q":[EN]})
            app.openPirateBaySearch(JA)
            self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {"q":[JA]})
            app.openTrackerSearch(JA)
            self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {"nm":[JA]})
            saved = "https://example.test/keep?x=3"
            self.assertTrue(app.setTitleDownloadUrl(key,saved))
            for provider in ("piratebay","rutracker"):
                app.setDownloadSource(provider)
                app.openTitleDownload(key)
                self.assertEqual(opened.call_args.args[0], saved)
            app._player_view["current"] = {"showId":"unknown","path":"https://example.test/private","showTitle":"Private"}
            app.openPirateBayForCurrent()
            self.assertFalse(urlsplit(opened.call_args.args[0]).query)

    def test_local_linked_anime_and_native_only_form(self):
        app = self.app
        folder = self.root / "Anime" / JA
        folder.mkdir(parents=True)
        (folder/"S01E01.mkv").touch()
        app.settings["library_roots"] = [str(folder.parent)]
        app._reload_library(True, True)
        raw = next(x for x in app._built_by_id.values() if x["folder"] == JA)
        key = raw["id"]
        self.assertEqual(raw["kind"], "anime")
        notices = []
        app.toast.connect(lambda message, level: notices.append(message))
        with patch("links.open_url",return_value=True) as opened:
            app.openPirateBayForShow(key)
            self.assertFalse(urlsplit(opened.call_args.args[0]).query)
            self.assertTrue(notices)
            # Calendar aliases require the explicitly bound AniList ID, not a title match.
            link = dict(media=84, first=1, season=1, episode=1, localSeason=1, localEpisode=1)
            app.journal.save("anime_links", {key: link})
            app.journal.save("anilist_cache", {"84": {"titles": {"english": EN}, "times": {}},
                                               "85": {"titles": {"english": "Unrelated"}, "times": {}}})
            app.openPirateBayForShow(key)
            self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {"q":[EN]})
            app.journal.save("anime_links", {})
            app.openPirateBayForShow(key)
            self.assertFalse(urlsplit(opened.call_args.args[0]).query)
            manual = app.saveManualEntry("", "anime", "Местный псевдоним", "", False)
            self.assertTrue(app.linkManual(manual,key))
            app.openTrackerForShow(key)
            self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0]).query), {"nm":["Местный псевдоним"]})
            custom = "https://example.test/saved"
            self.assertTrue(app.setTitleDownloadUrl(key,custom))
            app.openTitleDownload(key)
            self.assertEqual(opened.call_args.args[0],custom)
