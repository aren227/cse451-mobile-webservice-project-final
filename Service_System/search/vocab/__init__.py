"""인상착의 어휘 (common/attributes.json, common/sentence.py 복사본)

배포 때는 Service_System 폴더만 올라가므로 복사본을 쓴다. 원본과 같은지는 테스트에서 확인.
"""
from functools import lru_cache

from .sentence import VOCAB_PATH, build_sentence as _build_sentence, load_vocab

FIELDS = ('gender', 'age_group', 'top_type', 'top_color', 'bottom_type',
          'bottom_color', 'hat', 'bag', 'carry')
COLOR_FIELDS = ('top_color', 'bottom_color')


@lru_cache(maxsize=1)
def get_vocab():
    return load_vocab(VOCAB_PATH)


@lru_cache(maxsize=None)
def field_values(field):
    """필드에 쓸 수 있는 값 목록 (unknown 제외)"""
    vocab = get_vocab()
    if field in COLOR_FIELDS:
        return frozenset(vocab['colors'])
    return frozenset(vocab['fields'][field]['values'])


def unknown_value():
    return get_vocab()['unknown_value']


def merge_colors(attrs):
    """어휘에서 뺀 색(남색·갈색)을 합친 색(검정)으로 (옛 에지·앱·기록 호환). 다른 값은 그대로"""
    merged = get_vocab().get('merged_colors', {})
    return {f: (merged.get(v, v) if f in COLOR_FIELDS and isinstance(v, str) else v) for f, v in (attrs or {}).items()}


def build_sentence(attrs):
    """속성 → 영어 정규 문장 (에지의 sentence_en과 같은 규칙)"""
    return _build_sentence(attrs or {}, get_vocab())


def value_ko(field, value):
    """화면 표시용 한글 값"""
    if value in (None, ''):
        return '-'
    if value == unknown_value():
        return '알 수 없음'
    vocab = get_vocab()
    if field in COLOR_FIELDS:
        spec = vocab['colors'].get(value)
    else:
        spec = vocab['fields'][field]['values'].get(value)
    return spec['ko'] if spec else value


def field_ko(field):
    return get_vocab()['fields'][field]['ko']
