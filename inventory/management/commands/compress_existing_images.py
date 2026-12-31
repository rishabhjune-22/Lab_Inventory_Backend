"""Compress and cap resolution of all existing ItemTypeImage files in place."""
import os
import tempfile
from django.core.management.base import BaseCommand
from inventory.models import ItemTypeImage
from inventory.services.images import MAX_IMAGE_DIMENSION, compress_image_bytes


class Command(BaseCommand):
    help = 'Compress all existing ItemTypeImage files on disk without reducing visual quality.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report potential savings without modifying any files.',
        )
        parser.add_argument(
            '--max-dimension',
            type=int,
            default=MAX_IMAGE_DIMENSION,
            help=f'Maximum width/height in pixels (default: {MAX_IMAGE_DIMENSION}).',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        max_dim = options['max_dimension']

        total_before = 0
        total_after = 0
        scanned = 0
        compressed_count = 0
        missing_count = 0
        skipped_count = 0

        seen_paths = set()
        for img in ItemTypeImage.objects.order_by('pk').iterator():
            if not img.image:
                continue
            try:
                path = img.image.path
            except Exception:
                missing_count += 1
                continue
            if path in seen_paths:
                continue
            seen_paths.add(path)
            if not os.path.isfile(path):
                missing_count += 1
                continue
            scanned += 1
            ext = os.path.splitext(path)[1].lower()
            with open(path, 'rb') as f:
                orig = f.read()
            before = len(orig)
            total_before += before
            out = compress_image_bytes(orig, ext, max_dimension=max_dim)
            after = len(out)
            if after < before:
                compressed_count += 1
                total_after += after
                pct = ((before - after) / before) * 100
                self.stdout.write(
                    f'{"[DRY-RUN] " if dry_run else ""}#{img.pk} {os.path.basename(path)}: '
                    f'{before / 1024:.1f} KB -> {after / 1024:.1f} KB (-{pct:.1f}%)'
                )
                if not dry_run:
                    st = os.stat(path)
                    fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(path), suffix=ext)
                    try:
                        with os.fdopen(fd, 'wb') as tf:
                            tf.write(out)
                        os.chmod(tmp_path, st.st_mode & 0o777)
                        os.replace(tmp_path, path)
                    except Exception:
                        if os.path.exists(tmp_path):
                            os.unlink(tmp_path)
                        raise
            else:
                skipped_count += 1
                total_after += before

        saved = total_before - total_after
        pct_total = (saved / total_before * 100) if total_before else 0.0
        self.stdout.write(
            self.style.SUCCESS(
                f'{"[DRY-RUN] " if dry_run else ""}Done: scanned={scanned}, compressed={compressed_count}, '
                f'already_optimal={skipped_count}, missing={missing_count}, '
                f'before={total_before / (1024 * 1024):.2f} MB, after={total_after / (1024 * 1024):.2f} MB, '
                f'saved={saved / (1024 * 1024):.2f} MB ({pct_total:.1f}%)'
            )
        )
