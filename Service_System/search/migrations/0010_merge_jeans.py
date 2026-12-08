"""어휘에서 청바지를 빼고 긴바지로 합침 (decisions D12): 저장된 목격 속성·검색어를 같은 규칙으로 바꿈

VLM이 청바지를 33%만 청바지로 읽음(나머지는 긴바지). 청바지는 하의 색(파랑)으로 구분한다.
마이그레이션은 그때 규칙을 그대로 고정해 둬야 하므로 attributes.json을 읽지 않고 표를 여기 적는다.
"""
from django.db import migrations

MERGED = {'bottom_type': {'jeans': 'pants'}}


def merge(attrs):
    if not isinstance(attrs, dict):
        return attrs, False
    out = {f: (MERGED.get(f, {}).get(v, v) if isinstance(v, str) else v) for f, v in attrs.items()}
    return out, out != attrs


def forwards(apps, schema_editor):
    for model, field in (('Sighting', 'attributes'), ('SearchCase', 'query_attrs')):
        Model = apps.get_model('search', model)
        for obj in Model.objects.only('id', field).iterator():
            new, changed = merge(getattr(obj, field))
            if changed:
                Model.objects.filter(pk=obj.pk).update(**{field: new})


class Migration(migrations.Migration):
    dependencies = [('search', '0009_merge_navy_brown')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
