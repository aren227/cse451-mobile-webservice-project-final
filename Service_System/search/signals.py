from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import MapInfo, Sighting


@receiver(post_delete, sender=Sighting)
def delete_sighting_files(sender, instance, **kwargs):
    # 보존기간 삭제·관리자 삭제 모두 크롭/프레임 파일까지 지움
    for f in (instance.image, instance.frame_image):
        if f and f.name:
            f.storage.delete(f.name)


@receiver(post_delete, sender=MapInfo)
def delete_map_file(sender, instance, **kwargs):
    if instance.image and instance.image.name:
        instance.image.storage.delete(instance.image.name)
