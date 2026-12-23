"""Uploads need a valid signed link, and only listed sites are trusted."""
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from core import media

pytestmark = pytest.mark.django_db


@pytest.fixture
def upload(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path

    def _save(name='job_photos/a b.png', content=b'data'):
        return default_storage.save(name, ContentFile(content))
    return _save


def test_unsigned_and_tampered_links_are_refused(client, upload):
    url = default_storage.url(upload())
    other = default_storage.url(upload('exports/revenue.xlsx'))
    assert client.get(urlsplit(url).path).status_code == 403
    # A signature for one file must not open another.
    swapped = f'{urlsplit(other).path}?{urlsplit(url).query}'
    assert client.get(swapped).status_code == 403


def test_signed_link_serves_the_file(client, upload):
    response = client.get(default_storage.url(upload()))
    assert response.status_code == 200
    assert b''.join(response.streaming_content) == b'data'
    assert response['Content-Type'] == 'image/png'


def test_link_expires(client, upload, monkeypatch):
    url = default_storage.url(upload())
    expires = int(parse_qs(urlsplit(url).query)['expires'][0])
    monkeypatch.setattr(media.time, 'time', lambda: expires + 1)
    assert client.get(url).status_code == 403


def test_uploaded_html_is_downloaded_not_rendered(client, upload):
    response = client.get(default_storage.url(upload('customer_documents/x.html')))
    assert response['Content-Disposition'].startswith('attachment')


def test_missing_file_is_404(client, upload):
    assert client.get(default_storage.url('job_photos/none.png')).status_code == 404


def test_report_download_link_is_signed(client, upload):
    from reports.views import ReportsViewSet

    name = upload('exports/revenue.xlsx')
    url = ReportsViewSet._signed_download(f'/media/{name}')
    assert client.get(url).status_code == 200


def test_unlisted_vercel_site_is_not_trusted(client):
    response = client.get('/api/healthz/', HTTP_ORIGIN='https://attacker-site.vercel.app')
    assert 'access-control-allow-origin' not in response.headers
