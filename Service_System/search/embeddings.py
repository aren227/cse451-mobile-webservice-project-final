"""임베딩 인코딩 (contracts §3): L2 정규화 float32 → little-endian 바이트 → base64"""
import base64
import binascii

import numpy as np

MAX_DIM = 4096


def decode_b64(b64, dim):
    """base64 문자열 → 저장용 바이트 (길이·값 검사 후 다시 L2 정규화)"""
    if not isinstance(b64, str) or not b64:
        raise ValueError('base64 문자열이 필요합니다.')
    try:
        dim = int(dim)
    except (TypeError, ValueError):
        raise ValueError('emb_dim이 정수가 아닙니다.')
    if not 1 <= dim <= MAX_DIM:
        raise ValueError(f'emb_dim은 1~{MAX_DIM} 사이여야 합니다.')
    try:
        # x-www-form-urlencoded로 오면 '+'가 공백이 되므로 되돌림
        raw = base64.b64decode(b64.strip().replace(' ', '+'), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError('base64 형식이 아닙니다.')
    if len(raw) != dim * 4:
        raise ValueError(f'길이가 맞지 않습니다 (float32 {dim}개 = {dim * 4}바이트, 받은 것 {len(raw)}바이트).')
    v = np.frombuffer(raw, dtype='<f4').astype(np.float32)
    if not np.all(np.isfinite(v)):
        raise ValueError('NaN/Inf 값이 있습니다.')
    n = float(np.linalg.norm(v))
    if n < 1e-8:
        raise ValueError('영벡터입니다.')
    return to_bytes(v / n)


def to_bytes(v):
    return np.asarray(v, dtype='<f4').tobytes()


def from_bytes(b):
    if b is None:
        return None
    b = bytes(b)
    if not b:
        return None
    return np.frombuffer(b, dtype='<f4').astype(np.float32)


def encode_b64(v):
    """테스트·도구용: 벡터 → 정규화 → base64"""
    v = np.asarray(v, dtype=np.float32)
    v = v / max(float(np.linalg.norm(v)), 1e-12)
    return base64.b64encode(to_bytes(v)).decode('ascii')


def normalize(v):
    v = np.asarray(v, dtype=np.float32)
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v
