"""어휘에서 남색·갈색을 빼고 검정으로 합침 (decisions D10): 저장된 목격 속성·검색어를 같은 규칙으로 바꿈

마이그레이션은 그때 규칙을 그대로 고정해 둬야 하므로 attributes.json을 읽지 않고 표를 여기 적는다.
"""
from django.db import migrations

MERGED = {'navy': 'black', 'brown': 'black'}
COLOR_FIELDS = ('top_color', 'bottom_color')


def merge(attrs):
    if not isinstance(attrs, dict):
        return attrs, False
    out = {f: (MERGED.get(v, v) if f in COLOR_FIELDS and isinstance(v, str) else v) for f, v in attrs.items()}
    return out, out != attrs


def forwards(apps, schema_editor):
    for model, field in (('Sighting', 'attributes'), ('SearchCase', 'query_attrs')):
        Model = apps.get_model('search', model)
        for obj in Model.objects.only('id', field).iterator():
            new, changed = merge(getattr(obj, field))
            if changed:
                Model.objects.filter(pk=obj.pk).update(**{field: new})


class Migration(migrations.Migration):
    dependencies = [('search', '0008_drop_embeddings')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
