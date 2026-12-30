"""Characterize the bridge's extracted data projections independently of Qt scheduling."""
from copy import deepcopy
import unittest

import bridge_projection as projection
import i18n
from library_model import catalog_kind
from viewmodel import plural


class ProjectionTests(unittest.TestCase):
    def test_suggestions_rank_prefix_deduplicate_by_case_and_cap(self):
        views = [
            dict(kind='series', displayTitle='Late sample', yearText=2020),
            dict(kind='series', displayTitle=' Sample B ', originalTitle='Original'),
            dict(kind='series', folder='Sample A'),
            dict(kind='series', displayTitle='SAMPLE A', yearText='duplicate'),
            dict(kind='series', displayTitle='Sample C'),
            dict(kind='series', displayTitle='Another sample'),
            dict(kind='anime', displayTitle='Sample 0'),
            dict(kind='series', displayTitle='Not a match'),
        ]
        original = deepcopy(views)
        rows = projection.local_title_suggestions(views, 'SAMPLE', 'series')
        self.assertEqual([r['title'] for r in rows], ['Sample A', 'Sample B', 'Sample C', 'Another sample'])
        self.assertEqual(rows[1], dict(title='Sample B', year='', originalTitle='Original', source='library'))
        self.assertEqual(views, original)
        self.assertEqual(projection.local_title_suggestions([], 'Sample', 'series'), [])
        self.assertEqual(projection.local_title_suggestions(views, 'НЕТ', 'series'), [])
        self.assertEqual(projection.local_title_suggestions([dict(kind='anime', folder='Мой сериал')], 'СЕРИАЛ', 'anime')[0]['title'], 'Мой сериал')

    def test_merge_prefers_local_and_normalizes_remote_without_mutating(self):
        local = [dict(title='One', source='library', year=1984, originalTitle='Original')]
        remote = [None, dict(title='ONE', year=2020), dict(title=' '), dict(title=' Two ', year=2024),
                  dict(title='Three'), dict(title='Four'), dict(title='Five')]
        old = deepcopy((local, remote))
        self.assertEqual(projection.merge_title_suggestions(local, remote), [
            dict(title='One', source='library', year='1984', originalTitle='Original'),
            dict(title='Two', source='tmdb', year='2024', originalTitle=''),
            dict(title='Three', source='tmdb', year='', originalTitle=''),
            dict(title='Four', source='tmdb', year='', originalTitle=''),
        ])
        self.assertEqual((local, remote), old)
        self.assertEqual(projection.merge_title_suggestions([], None), [])

    def test_selected_overview_preserves_episode_source(self):
        show = dict(id='sample', seasons=[dict(season=1, episodes=[{'name':'one'}]), dict(season=2, episodes=[])])
        original = deepcopy(show)
        self.assertEqual(projection.selected_overview(show), dict(id='sample', seasons=[dict(season=1,rowCount=1),dict(season=2,rowCount=0)]))
        self.assertEqual(show, original)
        self.assertEqual(projection.selected_overview({}), {})

    def test_header_empty_and_filtered_localized_with_exact_existing_text(self):
        self.addCleanup(i18n.set_language,'ru')
        args = dict(page='continue', previous_title='Old', previous_subtitle='Old sub', built=None,
                    views=[], library_error=False, loading=True, continue_views=[], search='', library_views=[],
                    counts={'series':0, 'anime':0, 'movie':0}, selected_view={}, player_view={}, filters={},
                    tr=i18n.tr, plural=plural, catalog_kind=catalog_kind)
        for locale in ('ru','en'):
            i18n.set_language(locale)
            self.assertEqual(projection.page_header(**args), (i18n.tr('Продолжить просмотр'), i18n.tr('Загрузка библиотеки…')))
            self.assertEqual(projection.page_header(**dict(args,library_error=True,loading=False))[1], i18n.tr('Ошибка загрузки библиотеки'))
            self.assertEqual(projection.page_header(**dict(args,page='library',search='  Test  ',library_views=[{}]))[1], i18n.tr('Поиск «{}» · найдено {}').format('Test',1))
            self.assertEqual(projection.page_header(**dict(args,page='library',search='Test',library_views=[{}],filters={'status':'x'}))[1], i18n.tr('Найдено: {}').format(1))
            self.assertEqual(projection.page_header(**dict(args,page='anime',views=[dict(kind='movie',catalogKind='anime',episodeCount=0)],counts=dict(anime=1)))[1], i18n.tr('Тайтлов: {} · Фильмов: {} · Серий: {}').format(1,1,0))
            self.assertEqual(projection.page_header(**dict(args,page='show',selected_view=dict(displayTitle='X',kindLabel='Сериал',originalTitle='Y',yearText=2024))), ('X', f"{i18n.tr('Сериал')} · Y · 2024"))
        self.assertEqual(projection.page_header(**dict(args,page='unknown')), ('Old','Old sub'))
