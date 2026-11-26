"""Maintenance commands for V3 (run manually or from a scheduler).

    python -m app.v3.maintenance purge-images

Image files are removed only AFTER the database transaction commits, so a rollback never leaves
rows pointing at deleted files.
"""
import sys
from app.v3 import database as db
from app.v3 import donation_media as media
from app.v3 import donation_service as dsvc


def purge_images() -> int:
    with db.get_db(write=True) as c:
        keys = dsvc.purge_expired_images(c)
    for key in keys:
        media.remove(key)
    return len(keys)


if __name__ == '__main__':
    if sys.argv[1:] == ['purge-images']:
        print(f'purged {purge_images()} image(s)')
    else:
        print('usage: python -m app.v3.maintenance purge-images')
        sys.exit(2)
