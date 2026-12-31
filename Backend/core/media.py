"""Uploaded files on local disk, readable only through short-lived signed links.

Uploads include customer documents, device photos, signatures and financial
exports. This gives local storage the same behaviour as S3 pre-signed URLs, so
links work in <img> tags and on the public tracking page without exposing files
to anyone who guesses a path.
"""

import mimetypes
import time

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.signing import BadSignature, Signer
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.utils.http import urlencode
from django.views.decorators.http import require_safe

LINK_WINDOW_SECONDS = 60 * 60
INLINE_TYPES = {
    'application/pdf', 'image/gif', 'image/jpeg', 'image/png',
    'image/vnd.microsoft.icon', 'image/webp', 'image/x-icon',
}
_signer = Signer(salt='core.media')


def _signature(name, expires):
    return _signer.signature(f'{name}:{expires}')


def sign_media_url(url, name):
    """Return url valid for one to two hours.

    Expiry is rounded to the hour so repeated API responses keep the same link
    and browsers can cache the file.
    """
    window = int(time.time()) // LINK_WINDOW_SECONDS
    expires = (window + 2) * LINK_WINDOW_SECONDS
    query = urlencode({'expires': expires, 'signature': _signature(name, expires)})
    return f'{url}?{query}'


def _is_valid(name, expires, signature):
    try:
        if int(expires) < time.time():
            return False
        _signer.unsign(f'{name}:{expires}:{signature}')
    except (BadSignature, TypeError, ValueError):
        return False
    return True


class SignedMediaStorage(FileSystemStorage):
    """Local storage whose URLs carry an expiring signature."""

    def url(self, name):
        return sign_media_url(super().url(name), str(name).replace('\\', '/'))


@require_safe
def serve_media(request, path):
    if not _is_valid(path, request.GET.get('expires'), request.GET.get('signature')):
        return HttpResponseForbidden('This file link is invalid or has expired.')
    storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    try:
        file = storage.open(path)
    except (FileNotFoundError, IsADirectoryError, PermissionError) as exc:
        raise Http404('File not found.') from exc
    content_type = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    response = FileResponse(
        file, content_type=content_type,
        # Never render uploaded HTML or SVG on the application's own origin.
        as_attachment=content_type not in INLINE_TYPES,
    )
    response['Cache-Control'] = 'private, max-age=3600'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
