"""节点账号密码的对称加密（纯标准库，零外部依赖）。

用 SHA-256 计数器模式生成密钥流做 XOR 加密，密钥取自 SECRET_KEY，
每条密文带 16 字节随机 nonce。目标是不让凭据以明文落库/落备份，
不是替代密码学库；SECRET_KEY 变更后旧密文无法解密（返回空串）。
"""
import base64
import hashlib
import hmac
import os

from config import config

_PREFIX = "enc:v1:"


def _seed():
    base = str(getattr(config, "SECRET_KEY", "") or "")
    return hashlib.sha256(("cloudfrp-secretbox:" + base).encode()).digest()


def _keystream(nonce, length):
    out = bytearray()
    counter = 0
    seed = _seed()
    while len(out) < length:
        out += hashlib.sha256(seed + nonce + counter.to_bytes(4, "big")).digest()
        counter += 1
    return bytes(out[:length])


def encrypt(value):
    """加密字符串；空值返回空串。"""
    text = str(value or "")
    if not text:
        return ""
    nonce = os.urandom(16)
    data = text.encode("utf-8")
    cipher = bytes(a ^ b for a, b in zip(data, _keystream(nonce, len(data))))
    tag = hmac.new(_seed(), nonce + cipher, hashlib.sha256).hexdigest()[:32]
    return (_PREFIX + nonce.hex() + ":" + base64.b64encode(cipher).decode()
            + ":" + tag)


def decrypt(value):
    """解密；遇到明文（历史数据）原样返回，解密失败返回空串。"""
    text = str(value or "")
    if not text.startswith(_PREFIX):
        return text
    try:
        _, _, rest = text.partition(_PREFIX)
        nonce_hex, _, tail = rest.partition(":")
        cipher_b64, _, tag = tail.partition(":")
        nonce = bytes.fromhex(nonce_hex)
        cipher = base64.b64decode(cipher_b64)
        expect = hmac.new(_seed(), nonce + cipher, hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(tag, expect):
            return ""   # 篡改或密钥变更
        plain = bytes(a ^ b for a, b in zip(cipher, _keystream(nonce, len(cipher))))
        return plain.decode("utf-8")
    except Exception:
        return ""


def is_encrypted(value):
    return str(value or "").startswith(_PREFIX)
