"""Characterization tests for bridge media projections and their unchanged adapters."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from bridge import ControlBridge
import bridge_media_projection as projection


class MediaProjectionTests(unittest.TestCase):
    def test_playing_path_requires_running_local_file(self):
        path = r'C:\synthetic\episode.mkv'
        self.assertEqual(projection.playing_path(dict(running=True, idle=False, path=path)), path)
        for raw in ({}, dict(running=False, path=path), dict(running=True, idle=True, path=path),
                    dict(running=True, path='https://example.invalid/stream'),
                    dict(running=True, path=123), dict(running=True, path='')):
            self.assertEqual(projection.playing_path(raw), '')

    def test_current_media_title_is_exact_and_does_not_mutate_source(self):
        path = r'C:\synthetic\episode.mkv'
        current = dict(path=path.lower(), inLibrary=True, kind='series',
                       showTitle='  Мой сериал ', label=' S00E02 ', episodeTitle=' Спецвыпуск ')
        original = deepcopy(current)
        same = lambda a, b: a.casefold() == b.casefold()
        self.assertEqual(projection.desired_media_title(path, current, same), (path, 'Мой сериал · S00E02 · Спецвыпуск'))
        self.assertEqual(projection.desired_media_title(path, dict(current, showTitle='English title', episodeTitle='', label=''), same), (path, 'English title'))
        self.assertEqual(projection.desired_media_title(path, dict(current, kind='movie', showTitle='Movie', yearText=2024), same), (path, 'Movie (2024)'))
        self.assertEqual(projection.desired_media_title(path, dict(current, kind='movie', showTitle='Movie (2024)', yearText=2024), same), (path, 'Movie (2024)'))
        self.assertEqual(current, original)
        for row in (None, [], {}, dict(current, inLibrary=False), dict(current, path='different'),
                    dict(current, showTitle='  ')):
            self.assertEqual(projection.desired_media_title(path, row, same), ('', ''))

    def test_bridge_keeps_early_playing_path_guard_and_path_equivalence_hook(self):
        harness = SimpleNamespace(_playing_path=lambda: '')
        self.assertEqual(ControlBridge._desired_media_title(harness), ('', ''))
        harness._playing_path = lambda: 'local'
        harness._player_view = dict(current=dict(path='different', inLibrary=True, showTitle='Title'))
        harness._same_path = Mock(return_value=True)
        self.assertEqual(ControlBridge._desired_media_title(harness), ('local', 'Title'))
        harness._same_path.assert_called_once_with('local', 'different')

    def test_season_roster_retains_encounter_order_specials_and_fallback(self):
        raw = dict(episodes=[None, {'season':'2'}, {'season':0}, {'season':'invalid'}, {'season':2}, {}, {'season':'1'}],
                   seasons=[{'season':99}])
        original = deepcopy(raw)
        self.assertEqual(projection.show_seasons(raw), [2,0,1])
        self.assertEqual(raw, original)
        self.assertEqual(projection.show_seasons(dict(episodes=[None, {'season':'bad'}], seasons=[None, {'season':'3'},{'season':0},{'season':'3'}])), [3,0])
        self.assertEqual(projection.show_seasons({}), [])

    def test_preferred_season_current_show_overrides_progress_even_specials(self):
        raw = dict(id='same',progress=dict(active_season='2'))
        self.assertEqual(projection.preferred_season(raw, {}), 2)
        self.assertEqual(projection.preferred_season(raw, dict(current=dict(showId='other',season=9))), 2)
        self.assertEqual(projection.preferred_season(raw, dict(current=dict(showId='same',season=0))), 0)
        self.assertIsNone(projection.preferred_season(raw, dict(current=dict(showId='same',season='bad'))))
        self.assertIsNone(projection.preferred_season(dict(progress='bad'), {}))
        self.assertIsNone(projection.preferred_season({}, {}))

    def test_bridge_requests_only_first_or_preferred_known_season(self):
        raw=dict(id='same',episodes=[dict(season=2),dict(season=0),dict(season=1)])
        harness = SimpleNamespace(features=dict(online=True), _built_by_id={'same':raw},
                                 _show_seasons=projection.show_seasons,
                                 tmdb=SimpleNamespace(request_episode_ratings=Mock()))
        for preferred, expected in ((None,2),(0,0),('1',1),(99,2),('bad',2)):
            ControlBridge._request_show_ratings(harness,'same',preferred)
            harness.tmdb.request_episode_ratings.assert_called_with(raw,[expected])
        harness.tmdb.request_episode_ratings.reset_mock()
        harness.features['online']=False
        ControlBridge._request_show_ratings(harness,'same',0)
        harness.tmdb.request_episode_ratings.assert_not_called()

    def test_metadata_identity_ignores_progress_but_fences_title_changes(self):
        keys=('id','kind','folder','title','show_dir','linked_id','manual_url','manual')
        raw={key:'old-'+key for key in keys}
        identity=projection.metadata_identity(raw)
        self.assertEqual(identity,tuple(raw[key] for key in keys))
        self.assertEqual(identity,ControlBridge._metadata_identity(dict(raw,progress={'active_season':7})))
        for key in keys:
            self.assertNotEqual(projection.metadata_identity(dict(raw,**{key:'changed'})),identity)
        self.assertEqual(projection.metadata_identity(None),())
