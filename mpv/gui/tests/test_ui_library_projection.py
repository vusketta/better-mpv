"""Test the actual Qt bridge publication sequence with a synthetic library."""
from ui_fixture import WindowTests
from PySide6.QtTest import QTest


class LibraryProjectionWindowTests(WindowTests):
    def test_pub_snapshot_preserves_rows_and_signal_order(self):
        app=self.app
        app.setFeature('online',False)
        app.navigate('library')
        QTest.qWait(40)
        changes=[]
        names=('filtersChanged','calendarChanged','optionsChanged','storageChanged','activityChanged','continueShowsChanged',
               'countsChanged','selectedShowChanged','libraryShowsChanged','headerChanged')
        for name in names:
            getattr(app,name).connect(lambda n=name: changes.append(n))
        original=app._all_views
        app._publish_views(list(original))
        self.assertEqual(changes,[])
        self.assertIs(app._all_views,original)
        changed=dict(original[0], genres=['Synthetic genre'],linkedId='synthetic-manual',canContinue=not original[0]['canContinue'])
        app._storage_snapshot=object()
        app._publish_views([changed,*original[1:]])
        # Existing alias/calendar propagation publishes two calendar notifications.
        # Preserve the sequence rather than coalescing them in this refactor.
        self.assertEqual(changes,['filtersChanged','calendarChanged','calendarChanged','optionsChanged','storageChanged','continueShowsChanged','countsChanged','libraryShowsChanged'])
        self.assertIs(app._all_views[0],changed)
        self.assertIs(app._by_id[original[1]['id']],original[1])
        self.assertEqual(app._linked_ids['synthetic-manual'],changed['id'])
        self.assertIn('Synthetic genre',app._facets['genre'])
