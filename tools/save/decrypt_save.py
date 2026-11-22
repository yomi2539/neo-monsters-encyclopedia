#!/usr/bin/env python3
"""Neo Monsters (3.2.2) 存档解密工具。

逆向结论（来源：Ghidra 反编译 tools/re/ghidra/decompiled/main/UserSavedData.c / Utils.c / EasyAES.c）：

  读取路径:
    UserSavedData.LoadFromFileWithIndex()
      -> File.ReadAllBytes(sv_%d)
      -> Utils.DecryptWithIVHeader(bytes, uncompress=true)
           ivLen = keyHex==null ? 0x20 : hexLen/2      // IV = 前 32 字节
           iv    = data[0:32]
           ct    = data[32:]
           key   = HexStringToByteArray(StringLiteral_11233)   // 默认密钥
           EasyAES(key, iv) -> RijndaelManaged
                KeySize   = key.Length*8  (=256)
                BlockSize = iv.Length*8   (=256)   // 真 Rijndael-256，非 AES（AES 固定 128 位块）
                Mode      = CBC                   // 实测确认（伪码 vtable 推断不可靠）
                Padding   = PKCS7
           plain = DecryptBytes(ct)
           if uncompress: plain = Ionic.Zlib.ZlibStream.UncompressBuffer(plain)
      -> Encoding.Unicode.GetString(plain)          // UTF-16LE
      -> ZigZaJson.jsonDecode(str)

  密钥（global-metadata.dat 字符串常量，stringliteral.json idx=11232，Ghidra 标签 StringLiteral_11233）：
    c0af34985a199845a24397d558f90c1bc0afa4983a199845b24397d758f9091b

文件布局: [32B IV][Rijndael-256-CBC-PKCS7(zlib(UTF-16LE JSON))]

依赖: pip install py3rijndael
      （py3rijndael.Rijndael 是裸块密码原语，CBC 链接在本文件内实现）

用法:
  python3 tools/save/decrypt_save.py files/Saves/Save1/sv_580            # 打印 JSON
  python3 tools/save/decrypt_save.py --all                               # 全部解密到 tools/local/saves/
"""
import argparse
import glob
import os
import sys
import zlib

from py3rijndael import Rijndael

DEFAULT_KEY_HEX = "c0af34985a199845a24397d558f90c1bc0afa4983a199845b24397d758f9091b"
BLOCK_SIZE = 32  # 0x20，Utils.DecryptWithIVHeader 默认 IV 长度 == Rijndael 块长


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def rijndael256_cbc_decrypt(key: bytes, iv: bytes, ct: bytes) -> bytes:
    """Rijndael-256 CBC 解密（py3rijndael 只提供单块原语，链接在此实现）"""
    cipher = Rijndael(key, block_size=BLOCK_SIZE)
    if len(ct) % BLOCK_SIZE != 0:
        raise ValueError(f"密文长度 {len(ct)} 不是 {BLOCK_SIZE} 的倍数")
    out = []
    prev = iv
    for i in range(0, len(ct), BLOCK_SIZE):
        block = ct[i:i + BLOCK_SIZE]
        out.append(_xor(cipher.decrypt(block), prev))
        prev = block
    return b"".join(out)


def pkcs7_unpad(data: bytes, block_size: int = BLOCK_SIZE) -> bytes:
    if data and data[-1] <= block_size and data[-data[-1]:] == bytes([data[-1]]) * data[-1]:
        return data[:-data[-1]]
    return data


def decrypt_with_iv_header(data: bytes, key_hex: str = DEFAULT_KEY_HEX, uncompress: bool = True) -> bytes:
    """Utils$$DecryptWithIVHeader 的 Python 复现"""
    iv_len = len(key_hex) // 2
    if len(data) <= iv_len:
        raise ValueError("数据太短")
    plain = rijndael256_cbc_decrypt(bytes.fromhex(key_hex), data[:iv_len], data[iv_len:])
    plain = pkcs7_unpad(plain)
    return zlib.decompress(plain) if uncompress else plain


def read_save(path: str) -> str:
    """Utils$$ReadFromEncryptedFile 复现: 解密 -> 解压 -> UTF-16LE 文本"""
    raw = open(path, "rb").read()
    return decrypt_with_iv_header(raw, uncompress=True).decode("utf-16-le")


def main():
    ap = argparse.ArgumentParser(description="Neo Monsters 存档解密")
    ap.add_argument("files", nargs="*", help="sv_* 存档文件路径")
    ap.add_argument("--all", action="store_true", help="解密 files/Saves 下全部存档")
    ap.add_argument("-o", "--outdir", default=None, help="输出目录（--all 模式默认 tools/local/saves）")
    args = ap.parse_args()

    targets = args.files
    outdir = args.outdir
    if args.all:
        targets = sorted(glob.glob("files/Saves/*/sv_*"))
        outdir = outdir or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools", "local", "saves")
        os.makedirs(outdir, exist_ok=True)

    ok = fail = 0
    for path in targets:
        try:
            text = read_save(path)
            if outdir:
                dst = os.path.join(outdir, os.path.basename(path) + ".json")
                with open(dst, "w", encoding="utf-8") as f:
                    f.write(text)
                print(f"[OK] {path} -> {dst} ({len(text)} chars)")
            else:
                print(f"===== {path} =====")
                print(text[:4000])
            ok += 1
        except Exception as e:
            print(f"[FAIL] {path}: {e}", file=sys.stderr)
            fail += 1
    if args.all or len(targets) > 1:
        print(f"\ndone: {ok} ok, {fail} failed")


if __name__ == "__main__":
    main()
