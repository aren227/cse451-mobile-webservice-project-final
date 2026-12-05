import json
import unittest
from pathlib import Path

from django.test import SimpleTestCase
from rest_framework.test import APIClient

from search.vocab import VOCAB_PATH, build_sentence, get_vocab

VOCAB_DIR = Path(VOCAB_PATH).parent
COMMON_DIR = Path(__file__).resolve().parents[3] / 'common'  # 레포 루트의 common/


class VocabCopyTest(SimpleTestCase):
    """search/vocab/ 복사본이 common/ 원본과 같은지 (배포 폴더에는 common/이 없으므로 skip)"""

    @unittest.skipUnless(COMMON_DIR.is_dir(), 'common/ 폴더 없음 (배포 환경)')
    def test_copies_are_identical_to_common(self):
        for name in ('attributes.json', 'sentence.py'):
            with self.subTest(name=name):
                self.assertEqual((VOCAB_DIR / name).read_bytes(), (COMMON_DIR / name).read_bytes(),
                                 f'{name}이 common/과 다릅니다. common/에서 다시 복사하세요.')


class SentenceTest(SimpleTestCase):
    def test_all_test_vectors(self):
        vectors = get_vocab()['sentence']['test_vectors']
        self.assertGreaterEqual(len(vectors), 5)
        for tv in vectors:
            with self.subTest(attrs=tv['attrs']):
                self.assertEqual(build_sentence(tv['attrs']), tv['sentence'])

    def test_query_attrs_with_nulls(self):
        attrs = {'gender': 'male', 'age_group': 'senior', 'top_type': 'padding', 'top_color': 'gray',
                 'bottom_type': 'pants', 'bottom_color': 'black', 'hat': None, 'bag': None, 'carry': 'cane'}
        self.assertEqual(build_sentence(attrs),
                         'a photo of an elderly man wearing a gray padded jacket and black pants, carrying a cane.')


class VocabApiTest(SimpleTestCase):
    def test_vocab_is_public_and_same_as_file(self):
        r = APIClient().get('/api/vocab/')
        self.assertEqual(r.status_code, 200)
        with open(VOCAB_PATH, encoding='utf-8') as f:
            self.assertEqual(r.json(), json.load(f))
