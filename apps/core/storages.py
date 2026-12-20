import os
from django.conf import settings
from storages.backends.s3 import S3Storage


class S3MediaStorage(S3Storage):
    """
    Custom S3 Storage Wrapper for Django Media Files.
    Extends S3Storage backend with pre-configured location prefixes,
    file overwrite protections, and custom bucket configurations.
    """
    location = 'media'
    file_overwrite = False
    default_acl = None
    querystring_auth = False


class S3StaticStorage(S3Storage):
    """
    Custom S3 Storage Wrapper for Django Static Assets.
    """
    location = 'static'
    default_acl = None
