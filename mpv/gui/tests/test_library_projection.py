"""Characterization tests for library projections used during bridge publication."""
from copy import deepcopy
import unittest
import library_model as model


class LibraryProjectionTests(unittest.TestCase):
    def test_snapshot_identity_is_strict_and_unchanged_rows_remain_shared(self):
        a, b = dict(id='a',canContinue=True), dict(id='b',canContinue=False)
        rows = [a,b]
        self.assertTrue(model.same_rows(rows, list(rows)))
        self.assertFalse(model.same_rows(rows,[dict(a),b]))
        self.assertFalse(model.same_rows(rows,[b,a]))
        self.assertFalse(model.same_rows(rows,[a]))
        self.assertTrue(model.same_rows([],[]))
        self.assertIs(model.view_index(rows)['a'],a)
        self.assertIs(model.continuing_views(rows)[0],a)
        self.assertEqual(model.continuing_views([]),[])

    def test_facets_counts_aliases_and_watchlist_use_catalog_kind(self):
        rows = [dict(id='series',kind='series',genres=['Drama','Comedy'],yearText='2024',canContinue=True,linkedId='manual'),
                dict(id='anime-movie',kind='movie',catalogKind='anime',genres=['Drama'],yearText='2020',canContinue=False),
                dict(id='missing',kind='movie',genres=[],yearText='',missing=True,canContinue=False),
                dict(id='offline',kind='movie',genres=['Comedy'],yearText='2024',missing=True,offline=True,canContinue=False)]
        original=deepcopy(rows)
        self.assertEqual(model.view_facets(rows),dict(genre=['Comedy','Drama'],year=['2024','2020']))
        self.assertEqual(model.view_counts(rows,1), {'continue':1,'series':1,'anime':1,'movie':2,'missing':1,'all':4})
        self.assertEqual(model.view_counts([],0), {'continue':0,'series':0,'anime':0,'movie':0,'missing':0,'all':0})
        self.assertEqual(model.linked_aliases(rows), {'manual':'series'})
        self.assertEqual(model.linked_aliases([rows[0],dict(id='replacement',linkedId='manual')]),{'manual':'replacement'})
        selected=model.watchlist_selection(rows, {'anime-movie':True,'series':True}, 'anime')
        self.assertEqual(selected,[rows[1]])
        self.assertIs(selected[0],rows[1])
        self.assertEqual(model.watchlist_selection(rows, {'anime-movie':True,'series':True}, 'all'),rows[:2])
        self.assertEqual(rows,original)

    def test_activity_projection_checks_only_fields_or_catalog_membership(self):
        old=dict(id='a',posterUrl='poster',backdropUrl='back',displayTitle='name',progress=0)
        previous={'a':old}
        self.assertFalse(model.activity_projection_changed(previous, {'a':{}},[dict(old,progress=1)]))
        for field in ('posterUrl','backdropUrl','displayTitle'):
            self.assertTrue(model.activity_projection_changed(previous, {'a':{}}, [dict(old,**{field:'updated'})]))
        self.assertTrue(model.activity_projection_changed(previous,{'b':{}},[dict(id='b')]))

    def test_calendar_comparison_keeps_position_only_updates_quiet_but_detects_moves(self):
        def show(first,second,**extra):
            return dict(episodes=[dict(progress=first),dict(progress=second)], **extra)
        old=show(dict(position=20),{})
        before={'a':old}
        self.assertFalse(model.calendar_progress_changed(before,before))
        self.assertFalse(model.calendar_progress_changed(before,{'a':show(dict(position=70),{})}))
        self.assertTrue(model.calendar_progress_changed(before,{'a':show({},dict(position=20))}))
        self.assertTrue(model.calendar_progress_changed(before,{'a':show(dict(position=20,finished=True),{})}))
        self.assertTrue(model.calendar_progress_changed(before,{'a':show(dict(position=20),{},linked_id='new')}))
        self.assertTrue(model.calendar_progress_changed(before,{'a':show(dict(position=20),{},manual=True)}))
        self.assertTrue(model.calendar_progress_changed(before,{}))

    def test_manual_link_candidates_keep_order_and_exclude_reserved_missing_offline(self):
        def item(key,**values):
            result=dict(id=key,kind='series',episodes=[{}],show_dir=key)
            result.update(values); return result
        rows=[item('entry',manual=True),item('first'),item('reserved'),item('other-manual',manual=True,pending_link='reserved'),
              item('linked',linked_id='old'),item('missing',missing=True),item('offline',offline=True),
              item('no-episodes',episodes=[{'missing':True}]),item('movie',kind='movie'),item('last')]
        built={r['id']:r for r in rows}
        views={key:dict(displayTitle=key.upper()) for key in built}
        self.assertEqual(model.manual_link_candidates('entry',built,views), [dict(key='first',title='FIRST',path='first'),dict(key='last',title='LAST',path='last')])
        self.assertEqual(model.manual_link_candidates('other-manual',built,views),[])
        self.assertEqual(model.manual_link_candidates('not-found',built,views),[])
