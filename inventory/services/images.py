"""Validation, storage, and soft-delete helpers for ItemType / component photos."""
import os
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.utils import timezone

from .common import record_audit

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB per image
ALLOWED_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}


def detect_image_extension(head: bytes):
    """Identify safe raster image format strictly from binary magic bytes."""
    if head.startswith(b'\xff\xd8\xff'):
        return '.jpg'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png'
    if head.startswith((b'GIF87a', b'GIF89a')):
        return '.gif'
    if len(head) >= 12 and head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return '.webp'
    return None


def validate_image_file(uploaded_file):
    if uploaded_file is None:
        raise ValidationError('Select an image file to upload.')
    size = getattr(uploaded_file, 'size', None)
    if not size or size <= 0:
        raise ValidationError('The uploaded image file is empty.')
    if size > MAX_IMAGE_BYTES:
        raise ValidationError('Each image must be 10 MB or smaller.')
    pos = uploaded_file.tell() if hasattr(uploaded_file, 'tell') else 0
    head = uploaded_file.read(32)
    if hasattr(uploaded_file, 'seek'):
        uploaded_file.seek(pos)
    ext = detect_image_extension(head)
    if ext is None:
        raise ValidationError('Upload a valid PNG, JPG, GIF, or WebP image. SVG and non-image files are not allowed.')
    return ext


def _build_safe_file(uploaded_file, ext):
    if hasattr(uploaded_file, 'seek'):
        uploaded_file.seek(0)
    data = uploaded_file.read()
    return ContentFile(data, name=f'{uuid4().hex}{ext}')


def active_images_for(item_type):
    if item_type is None:
        return []
    prefetched = getattr(item_type, 'active_images', None)
    if prefetched is not None:
        return list(prefetched)
    from inventory.models import ItemTypeImage
    return list(ItemTypeImage.objects.filter(item_type=item_type, is_deleted=False).select_related('uploaded_by').order_by('sort_order', 'pk'))


def serialize_item_image(img):
    return {
        'id': img.pk,
        'item_type_id': img.item_type_id,
        'url': img.image.url if img.image else '',
        'label': img.label,
        'sort_order': img.sort_order,
        'created_at': img.created_at,
        'uploaded_by': (img.uploaded_by.get_full_name() or img.uploaded_by.username) if img.uploaded_by_id else '',
    }


def save_uploaded_image(user, item_type, uploaded_file, label=''):
    from inventory.models import ItemTypeImage
    ext = validate_image_file(uploaded_file)
    label = ' '.join((label or '').split())[:120]
    safe_file = _build_safe_file(uploaded_file, ext)
    next_order = (
        ItemTypeImage.objects.filter(item_type=item_type, is_deleted=False)
        .values_list('sort_order', flat=True)
        .order_by('-sort_order')
        .first()
    )
    sort_order = (next_order + 1) if next_order is not None else 0
    img = ItemTypeImage.objects.create(
        item_type=item_type,
        image=safe_file,
        label=label,
        sort_order=sort_order,
        uploaded_by=user,
    )
    record_audit(
        user, 'catalog', 'item_type_image_upload',
        target_type='item_type', target_id=item_type.pk,
        target_label=f'{item_type.name} ({item_type.barcode})',
        details=f'Uploaded image #{img.pk}' + (f' ({label})' if label else ''),
    )
    return img


def replace_item_image(user, img, uploaded_file=None, label=None):
    update_fields = ['updated_at']
    replaced_file = False
    if uploaded_file is not None:
        ext = validate_image_file(uploaded_file)
        old_path = img.image.path if img.image else None
        img.image = _build_safe_file(uploaded_file, ext)
        update_fields.append('image')
        replaced_file = True
    if label is not None:
        img.label = ' '.join(str(label).split())[:120]
        update_fields.append('label')
    img.save(update_fields=update_fields)
    item_type = img.item_type
    record_audit(
        user, 'catalog', 'item_type_image_replace' if replaced_file else 'item_type_image_update',
        target_type='item_type', target_id=item_type.pk,
        target_label=f'{item_type.name} ({item_type.barcode})',
        details=('Replaced image' if replaced_file else 'Updated image label') + f' #{img.pk}' + (f' ({img.label})' if img.label else ''),
    )
    return img


def soft_delete_item_image(user, img):
    if img.is_deleted:
        raise ValidationError('This image is already deleted.')
    img.is_deleted = True
    img.deleted_at = timezone.now()
    img.deleted_by = user
    img.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by', 'updated_at'])
    item_type = img.item_type
    record_audit(
        user, 'catalog', 'item_type_image_soft_delete',
        target_type='item_type', target_id=item_type.pk,
        target_label=f'{item_type.name} ({item_type.barcode})',
        details=f'Soft-deleted image #{img.pk}' + (f' ({img.label})' if img.label else ''),
    )
    return img
