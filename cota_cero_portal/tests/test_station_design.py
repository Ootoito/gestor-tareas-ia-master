"""The administrator sees proposed station availability, never active controls."""
from copy import deepcopy
from django.test import TestCase
from cota_cero_portal.tests import test_optional_systems_editor as helpers
from cota_cero_portal.optional_systems import SYSTEM_KEYS
from cota_cero_portal.station_layout import station_layout
from cota_cero_portal.models import AuditoriaAdministracion


class StationDesignTests(TestCase):
    setUp = helpers.OptionalSystemsEditorTests.setUp
    route = helpers.OptionalSystemsEditorTests.route
    make = helpers.OptionalSystemsEditorTests.make
    data = helpers.OptionalSystemsEditorTests.data
    revision = helpers.OptionalSystemsEditorTests.revision

    def test_preview_and_saved_layout_match_without_publication(self):
        rev=self.make('DE','LAYOUT-QA')
        url=self.revision(rev)
        original=deepcopy(rev.parametros)
        count=AuditoriaAdministracion.objects.count()
        flags={k:False for k in SYSTEM_KEYS}
        flags.update(sonar_passive=True,radio_buoy=True,periscope_optical=True)
        data=self.data(rev,'DECLARED',flags,intent='preview')
        preview=self.client.post(url,data)
        self.assertTrue(preview.context['preview'],preview.context['form'].errors)
        expected=station_layout({'installed_systems':flags})
        self.assertEqual(preview.context['station_design'],expected)
        self.assertContains(preview,'data-group="chart" data-state="ABSENT"')
        self.assertContains(preview,'data-system="sonar_active" data-state="ABSENT"')
        self.assertContains(preview,'data-group="observation" data-state="UNIMPLEMENTED"')
        self.assertContains(preview,'data-group="communications" data-state="CORE"')
        rev.refresh_from_db()
        self.assertEqual(rev.parametros,original)
        self.assertEqual(AuditoriaAdministracion.objects.count(),count)
        self.assertEqual(self.client.post(url,{**data,'intent':'save'}).status_code,302)
        after=self.client.get(url)
        self.assertEqual(after.context['station_design'],expected)
        self.assertContains(after,'Publicar versión guardada')
        rev.refresh_from_db()
        self.assertIsNone(rev.publicada_en)
        self.assertTrue(all(g['href'] is None for g in expected['groups']))

    def test_legacy_and_failed_preview_do_not_invent_absence(self):
        rev=self.make('NUC','LAYOUT-OLD')
        url=self.revision(rev)
        page=self.client.get(url)
        self.assertContains(page,'data-group="observation" data-state="UNKNOWN"')
        self.assertContains(page,'data-group="chart" data-state="AVAILABLE"')
        flags={k:False for k in SYSTEM_KEYS}; del flags['radar']
        failed=self.client.post(url,self.data(rev,'DECLARED',flags,intent='preview'))
        self.assertFalse(failed.context['preview'])
        self.assertEqual(failed.context['station_design'],page.context['station_design'])
        self.assertContains(failed,'Versión guardada')
