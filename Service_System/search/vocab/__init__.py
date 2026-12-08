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


def merge_value(field, v):
    """어휘에서 뺀 값 → 합친 값 (옛 에지·앱·기록 호환). 색: merged_colors(남색·갈색 → 검정), 그 밖: merged_values(청바지 → 긴바지)"""
    if not isinstance(v, str):
        return v
    vocab = get_vocab()
    if field in COLOR_FIELDS:
        v = vocab.get('merged_colors', {}).get(v, v)
    return vocab.get('merged_values', {}).get(field, {}).get(v, v)


def merge_values(attrs):
    """속성 사본에 merge_value 적용. 다른 값은 그대로"""
    return {f: merge_value(f, v) for f, v in (attrs or {}).items()}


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
