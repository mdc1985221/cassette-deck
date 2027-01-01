# -*- coding: utf-8 -*-
"""
磁带机 Cassette Deck 卡座风格音乐播放器 - 本地服务端
仅使用 Python 标准库。负责：全盘音乐扫描 / 标签解析 / HTTP Range 流式播放 / 可选 ffmpeg 转码。

启动： python server.py   或双击 start.bat
"""
import os
import re
import io
import sys
import json
import time
import stat
import shutil
import string
import struct
import hashlib
import mimetypes
import threading
import subprocess
import traceback
import webbrowser
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# PyInstaller 冻结模式：静态资源在 _MEIPASS 临时解包目录（只读、每次启动重建），
# 索引 / 配置 / 缓存必须放在 EXE 旁边（持久、可写），否则重启后索引全丢。
FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
    BUNDLE = getattr(sys, "_MEIPASS", ROOT)
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))
    BUNDLE = ROOT

# 冻结模式（EXE）：优先使用 EXE 旁边的 static/ 文件夹（方便就地改样式、无需重打包），
# 若不存在则回退到 PyInstaller 内嵌的 _MEIPASS/static。
if FROZEN and os.path.isdir(os.path.join(ROOT, "static")):
    STATIC = os.path.join(ROOT, "static")
else:
    STATIC = os.path.join(BUNDLE, "static")
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(ROOT, "cache")
INDEX_FILE = os.path.join(DATA, "index.json")
CONFIG_FILE = os.path.join(DATA, "config.json")
PORT_START = int(os.environ.get("CD_PORT_START", "8765") or "8765")

for d in (DATA, CACHE):
    os.makedirs(d, exist_ok=True)
if not os.path.isdir(STATIC):
    os.makedirs(STATIC, exist_ok=True)

# ---------------------------------------------------------------- 配置 / 常量

AUDIO_EXT = {
    ".mp3", ".mp2", ".mp1", ".wav", ".wave", ".flac", ".m4a", ".m4b", ".aac",
    ".ogg", ".oga", ".opus", ".wma", ".ape", ".wv", ".mpc", ".tta", ".aif",
    ".aiff", ".aifc", ".au", ".snd", ".caf", ".amr", ".3gp", ".mp4", ".mka",
    ".webm", ".dsf", ".dff", ".dsd", ".tak", ".ac3", ".dts", ".mid", ".midi",
    ".rm", ".ra", ".m4r", ".alac", ".shn", ".pcm", ".vqf", ".spx", ".xm",
    ".mod", ".it", ".s3m",
}

# 浏览器（Chromium / Edge / Firefox）通常可直接解码的容器格式，直接送原文件、零重编码
NATIVE_EXT = {
    ".mp3", ".wav", ".wave", ".flac", ".m4a", ".m4b", ".aac", ".ogg", ".oga",
    ".opus", ".webm", ".mp4", ".mka", ".3gp", ".spx",
}

# 确定的无损编码（PCM / 无损压缩 / DSD）
LOSSLESS_EXT = {
    ".flac", ".wav", ".wave", ".aif", ".aiff", ".aifc", ".ape", ".wv", ".tta",
    ".tak", ".shn", ".dsf", ".dff", ".dsd", ".alac", ".pcm", ".caf", ".au", ".snd",
}

MIME = {
    ".mp3": "audio/mpeg", ".mp2": "audio/mpeg", ".mp1": "audio/mpeg",
    ".wav": "audio/wav", ".wave": "audio/wav", ".flac": "audio/flac",
    ".m4a": "audio/mp4", ".m4b": "audio/mp4", ".aac": "audio/aac",
    ".mp4": "audio/mp4", ".ogg": "audio/ogg", ".oga": "audio/ogg",
    ".opus": "audio/ogg", ".webm": "audio/webm", ".mka": "audio/webm",
    ".wma": "audio/x-ms-wma", ".ape": "audio/x-ape", ".wv": "audio/x-wavpack",
    ".aif": "audio/aiff", ".aiff": "audio/aiff", ".m4r": "audio/mp4",
}

SKIP_DIRS = {
    "windows", "programdata", "appdata", "$recycle.bin", "system volume information",
    "recovery", "winsxs", "config.msi", "msocache", "node_modules", ".git", ".svn",
    ".cache", "temp", "tmp", "cache", "crashdumps", "installer", "drivers",
    "perflogs", "boot", "efi", "nvidia", "intel", "amd", "symbols", "windows.old",
    "site-packages", "__pycache__", "dist-packages", "vendor", ".gradle", ".idea",
    ".vscode", ".workbuddy", "application data", "local settings", "cookies",
    "recent", "net-hood", "print-hood", "sendto", "templates", "startup",
}

# 这些路径里的音频基本都是系统提示音 / 软件音效 / 聊天语音，不是音乐
NON_MUSIC_PATH = (
    "\\windows\\media\\", "\\sounds\\", "\\sound\\", "\\sfx\\", "\\effects\\",
    "\\ringtones\\", "\\ringtone\\", "\\alarms\\", "\\notifications\\",
    "\\ui_sounds\\", "\\voice\\", "\\voices\\", "\\recordings\\", "\\record\\",
    "\\录音\\", "\\音效\\", "\\wechat files\\", "\\wxwork\\", "\\tencent files\\",
    "\\audiomessage\\", "\\audio_cache\\", "\\msg\\", "\\voice2\\",
)
VOICE_EXT = {".amr", ".awb", ".3gp", ".m4r", ".vox", ".dct", ".snd", ".au", ".ra", ".rm"}
NON_MUSIC_NAME = (
    "vid_", "img_", "aud_", "voice", "voicemail", "录音", "微信", "mmexport",
    "msg_", "ptt_", "ringtone", "alarm", "notification", "sfx_", "beep",
    "effect", "音效", "提示音", "按键音", "screenshot", "record_", "mic_",
    "amr_", "语音", "screenrecord", "mixkit_", "click", "ding", "msg",
    "preview", "试听", "sample_", "demo_", "promo",
)

# ---------------------------------------------------------------- 全局状态

LOCK = threading.Lock()
LIB = []                       # [{id, path, title, artist, album, ext, size, mtime, duration}]
PATH_MAP = {}                  # path -> track dict
TOKENS = {}                    # token -> file path (仅供本机)
JOBS = {}                      # key -> {status, error, started, out}
TOKEN_TTL = 3600               # token 保留 1 小时，防止长时间播放累积

def prune_tokens():
    """回收过期 token：只在写入新 token 时顺带调用，成本极低"""
    if len(TOKENS) < 200:
        return
    now = time.time()
    for k in [k for k, v in TOKENS.items() if now - v[1] > TOKEN_TTL]:
        TOKENS.pop(k, None)

def put_token(token, target):
    with LOCK:
        prune_tokens()
        TOKENS[token] = (target, time.time())
FFMPEG = None
COVER_CACHE = {}
SCAN = {
    "running": False, "scanned": 0, "found": 0, "current": "",
    "started": 0, "finished": 0, "error": "", "roots": [],
    "filtered": {"video": 0, "sfx": 0, "voice": 0},
}
INSTALL = {"running": False, "ok": False, "log": "", "done": False}


def load_config():
    cfg = {"roots": [], "auto_scan": True, "cache_limit_gb": 2.0}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    if not cfg.get("roots"):
        cfg["roots"] = [d + ":\\" for d in string.ascii_uppercase
                        if os.path.isdir(d + ":\\")]
    return cfg


def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


CONFIG = load_config()

# ---------------------------------------------------------------- 转码缓存自动淘汰
CACHE_LAST_USE = {}            # 缓存文件 -> 最近访问时间（内存态；重启后回退到 mtime）

def cache_usage():
    """返回 (字节数, 文件数)"""
    total = count = 0
    try:
        names = os.listdir(CACHE)
    except OSError:
        return 0, 0
    for n in names:
        fp = os.path.join(CACHE, n)
        if os.path.isfile(fp):
            try:
                total += os.path.getsize(fp); count += 1
            except OSError:
                pass
    return total, count

def touch_cache(path):
    with LOCK:
        CACHE_LAST_USE[path] = time.time()

def prune_cache():
    """超限按最久未用淘汰到 80% 水位；保护正在播放/预载与转码中的文件。
    返回 (释放字节, 删除个数)。配置 cache_limit_gb=0 表示不限制。"""
    try:
        limit_gb = float(CONFIG.get("cache_limit_gb", 2.0))
    except (ValueError, TypeError):
        limit_gb = 2.0
    if limit_gb <= 0:
        return 0, 0
    limit = limit_gb * 1024 ** 3
    files = []
    try:
        names = os.listdir(CACHE)
    except OSError:
        return 0, 0
    for n in names:
        if ".part" in n or not n.lower().endswith((".flac", ".mp3")):
            continue
        fp = os.path.join(CACHE, n)
        if not os.path.isfile(fp):
            continue
        try:
            st = os.stat(fp)
        except OSError:
            continue
        files.append((fp, st.st_size, st.st_mtime))
    total = sum(f[1] for f in files)
    if total <= limit:
        return 0, 0
    with LOCK:
        protected = {v[0] for v in TOKENS.values()}
        protected |= {j.get("out") for j in JOBS.values()
                      if j.get("status") == "running" and j.get("out")}
        last_use = dict(CACHE_LAST_USE)
    # 最久未用优先；内存无记录时回退到文件 mtime
    files.sort(key=lambda f: last_use.get(f[0], f[2]))
    target = int(limit * 0.8)
    freed = count = 0
    for fp, sz, _ in files:
        if total - freed <= target:
            break
        if fp in protected:
            continue
        try:
            os.remove(fp)
        except OSError:
            continue
        freed += sz; count += 1
        key = os.path.splitext(os.path.basename(fp))[0]
        with LOCK:
            CACHE_LAST_USE.pop(fp, None)
            JOBS.pop(key, None)      # 同步清 job，否则缓存已删却仍报 done、无法重新转码
    return freed, count


def find_external_player():
    """查找 foobar2000（DSD 原生 / DoP 输出用），支持用户手动指定便携版路径"""
    p = CONFIG.get("external_player")
    if p and os.path.isfile(p):
        return p
    candidates = []
    for base in (os.environ.get("ProgramFiles", "C:\\Program Files"),
                 os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"),
                 os.environ.get("LOCALAPPDATA", ""), os.environ.get("APPDATA", ""),
                 os.environ.get("USERPROFILE", "")):
        if base:
            candidates.append(os.path.join(base, "foobar2000", "foobar2000.exe"))
    for d in [x + ":\\" for x in string.ascii_uppercase if os.path.isdir(x + ":\\")]:
        for sub in ("foobar2000", "tools\\foobar2000", "PortableApps\\foobar2000"):
            candidates.append(os.path.join(d, sub, "foobar2000.exe"))
    for c in candidates:
        try:
            if c and os.path.isfile(c):
                return c
        except OSError:
            pass
    return ""


def save_index():
    tmp = INDEX_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(LIB, f, ensure_ascii=False)
    os.replace(tmp, INDEX_FILE)


def load_index():
    global LIB, PATH_MAP
    try:
        with open(INDEX_FILE, "r", encoding="utf-8") as f:
            items = json.load(f)
        items = [t for t in items if isinstance(t, dict) and os.path.isfile(t.get("path", ""))]
        for i, t in enumerate(items):
            t["id"] = i
        LIB = items
        PATH_MAP = {t["path"]: t for t in LIB}
    except Exception:
        LIB, PATH_MAP = [], {}


# ---------------------------------------------------------------- 标签解析

def _txt(raw):
    """解码 ID3 文本帧"""
    if not raw:
        return ""
    enc = raw[0] if raw[0] <= 3 else 0
    body = raw[1:]
    codecs = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}
    try:
        s = body.decode(codecs.get(enc, "latin-1"), errors="replace")
    except Exception:
        s = body.decode("latin-1", errors="replace")
    return s.strip("\x00 \r\n\t\ufeff")


def _synchsafe(b):
    return ((b[0] & 0x7f) << 21) | ((b[1] & 0x7f) << 14) | ((b[2] & 0x7f) << 7) | (b[3] & 0x7f)


def parse_id3v2(head):
    out = {}
    if len(head) < 10 or head[:3] != b"ID3":
        return out
    ver = head[3]
    size = _synchsafe(head[6:10])
    end = min(len(head), 10 + size)
    pos = 10
    if size > len(head) - 10:
        end = len(head)
    while pos + 10 <= end:
        fid = head[pos:pos + 4]
        if not all(32 <= c <= 126 for c in fid):
            break
        fsz = _synchsafe(head[pos + 4:pos + 8]) if ver == 4 else struct.unpack(">I", head[pos + 4:pos + 8])[0]
        if fsz <= 0 or pos + 10 + fsz > end + 4:
            break
        content = head[pos + 10:pos + 10 + fsz]
        key = fid.decode("ascii", "replace")
        if key in ("TIT2", "TPE1", "TALB", "TRCK", "TPE2", "TDRC", "TYER"):
            out[key] = _txt(content)
        elif key == "TXXX":
            # foobar2000 的 ReplayGain 写在 TXXX 自定义帧：description=replaygain_track_gain
            try:
                enc = content[0] if content and content[0] <= 3 else 0
                rest = content[1:]
                if enc in (1, 2):
                    z = rest.find(b"\x00\x00", 1)
                    desc_raw = rest[:z] if z >= 0 else b""
                    val_raw = rest[z + 2:] if z >= 0 else b""
                    cd = "utf-16-be" if enc == 2 else "utf-16"
                    desc = desc_raw.decode(cd, errors="replace")
                    val = val_raw.decode(cd, errors="replace")
                else:
                    z = rest.find(b"\x00")
                    desc_raw = rest[:z] if z >= 0 else b""
                    val_raw = rest[z + 1:] if z >= 0 else b""
                    cd = "latin-1" if enc == 0 else "utf-8"
                    desc = desc_raw.decode(cd, errors="replace")
                    val = val_raw.decode(cd, errors="replace")
                d = desc.strip("\x00 ").strip().lower()
                if d:
                    out["TXXX:" + d] = val.strip("\x00 ").strip()
            except Exception:
                pass
        elif key == "APIC" and "cover" not in out:
            try:
                enc = content[0]
                mime_end = content.find(b"\x00", 1)
                mime = content[1:mime_end].decode("latin-1") or "image/jpeg"
                p = mime_end + 1
                desc_end = content.find(b"\x00\x00", p)
                if enc in (1, 2):
                    desc_end = content.find(b"\x00\x00\x00", p) + (2 if enc == 2 else 0)
                pic = content[desc_end + (2 if enc in (0, 3) else 3):]
                if pic[:2] == b"\xff\xd8" or pic[:8] == b"\x89PNG\r\n\x1a\n":
                    out["cover"] = (mime, pic)
            except Exception:
                pass
        pos += 10 + fsz
    return out


def parse_id3v1(tail):
    if len(tail) < 128 or tail[-128:-125] != b"TAG":
        return {}
    d = tail[-128:]
    dec = lambda b: b.decode("gbk", errors="replace").strip("\x00 ").strip()
    return {"TIT2": dec(d[3:33]), "TPE1": dec(d[33:63]), "TALB": dec(d[63:93])}


def parse_vorbis_comment(body):
    out = {}
    try:
        # FLAC VorbisComment 块：偏移 0 即 LE32 vendor 长度（此前误从 4 起，标签从未解析成功）
        pos = 0
        vendor_len = struct.unpack_from("<I", body, pos)[0]
        pos += 4 + vendor_len
        count = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        for _ in range(min(count, 200)):
            n = struct.unpack_from("<I", body, pos)[0]
            pos += 4
            entry = body[pos:pos + n].decode("utf-8", errors="replace")
            pos += n
            if "=" in entry:
                k, v = entry.split("=", 1)
                out[k.upper()] = v
    except Exception:
        pass
    return out


def parse_flac(head):
    out = {}
    if head[:4] != b"fLaC":
        return out
    pos = 4
    while pos + 4 <= len(head):
        h = head[pos]
        last = h & 0x80
        btype = h & 0x7f
        length = int.from_bytes(head[pos + 1:pos + 4], "big")
        body = head[pos + 4:pos + 4 + length]
        if btype == 0 and len(body) >= 18:
            v = int.from_bytes(body[10:18], "big")
            sr = (v >> 44) & 0xfffff
            total = v & ((1 << 36) - 1)
            if sr and total:
                out["duration"] = round(total / sr, 2)
        elif btype == 4:
            c = parse_vorbis_comment(body)
            out["TIT2"] = c.get("TITLE", "")
            out["TPE1"] = c.get("ARTIST", "")
            out["TALB"] = c.get("ALBUM", "")
            out["TRCK"] = c.get("TRACKNUMBER", "")
            out["RG"] = c.get("REPLAYGAIN_TRACK_GAIN") or c.get("REPLAYGAIN_ALBUM_GAIN") or ""
        elif btype == 6 and "cover" not in out and len(body) > 32:
            try:
                p = 4
                mime_len = struct.unpack_from(">I", body, p)[0]
                p += 4
                mime = body[p:p + mime_len].decode("latin-1")
                p += mime_len
                desc_len = struct.unpack_from(">I", body, p)[0]
                p += 4 + desc_len + 16
                pic_len = struct.unpack_from(">I", body, p)[0]
                p += 4
                pic = body[p:p + pic_len]
                if pic:
                    out["cover"] = (mime, pic)
            except Exception:
                pass
        pos += 4 + length
        if last:
            break
    return out


def parse_ogg_tags(head):
    out = {}
    for m in re.finditer(rb"\x00?([A-Za-z_]+)=([^\x00\r\n]{1,300})", head[:131072]):
        k = m.group(1).decode("ascii", "replace").upper()
        if k in ("TITLE", "ARTIST", "ALBUM", "TRACKNUMBER", "GENRE",
                 "REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_ALBUM_GAIN") and k not in out:
            out[k] = m.group(2).decode("utf-8", errors="replace")
    return out


def _atoms(data, start, end, depth=0):
    """遍历 MP4 atom，产出 (type, payload_start, payload_end)"""
    pos = start
    while pos + 8 <= end and depth < 8:
        size = struct.unpack_from(">I", data, pos)[0]
        typ = data[pos + 4:pos + 8]
        head = 8
        if size == 1 and pos + 16 <= end:
            size = struct.unpack_from(">Q", data, pos + 8)[0]
            head = 16
        elif size == 0:
            size = end - pos
        if size < head or pos + size > end:
            break
        yield typ, pos + head, pos + size
        pos += size


def parse_mp4(head):
    out = {}
    names = {b"\xa9nam": "TIT2", b"\xa9ART": "TPE1", b"\xa9alb": "TALB",
             b"aART": "TPE2", b"\xa9day": "TDRC"}

    def walk(start, end, depth):
        for typ, ps, pe in _atoms(head, start, end, depth):
            if typ in (b"moov", b"udta", b"ilst", b"trak", b"mdia"):
                off = 4 if typ == b"meta" else 0
                walk(ps + off, pe, depth + 1)
            elif typ == b"meta":
                walk(ps + 4, pe, depth + 1)
            elif typ in names or typ in (b"trkn", b"covr"):
                for dt, ds, de in _atoms(head, ps, pe, depth + 1):
                    if dt != b"data":
                        continue
                    payload = head[ds + 8:de]
                    if typ == b"trkn" and len(payload) >= 6:
                        out["TRCK"] = str(struct.unpack_from(">H", payload, 2)[0])
                    elif typ == b"covr" and payload and "cover" not in out:
                        mime = "image/png" if payload[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
                        out["cover"] = (mime, payload)
                    elif typ in names:
                        out[names[typ]] = payload.decode("utf-8", errors="replace").strip("\x00 ")
            elif typ == b"mvhd" and "duration" not in out:
                try:
                    ver = head[ps]
                    if ver == 0 and ps + 20 <= pe:
                        ts, dur = struct.unpack_from(">II", head, ps + 12)
                        if ts:
                            out["duration"] = round(dur / ts, 2)
                except Exception:
                    pass

    walk(0, len(head), 0)
    return out


def read_tags(path):
    """返回 (tags dict, cover tuple|None)"""
    try:
        with open(path, "rb") as f:
            head = f.read(524288)
            f.seek(max(0, os.path.getsize(path) - 131072))
            tail = f.read(131072)
    except OSError:
        return {}, None
    ext = os.path.splitext(path)[1].lower()
    tags = {}
    if ext in (".mp3", ".mp2", ".mp1", ".tta", ".wav"):
        tags = parse_id3v2(head)
        if not tags.get("TIT2") and tail:
            v1 = parse_id3v1(tail)
            for k, v in v1.items():
                if v and not tags.get(k):
                    tags[k] = v
    elif ext in (".flac", ".dsf", ".dff"):
        tags = parse_flac(head)
    elif ext in (".ogg", ".oga", ".opus", ".spx"):
        tags = parse_ogg_tags(head)
    elif ext in (".m4a", ".m4b", ".mp4", ".m4r", ".alac", ".aac"):
        tags = parse_mp4(head)
    elif ext in (".ape", ".wv", ".mpc", ".wma"):
        tags = parse_id3v2(head) or {}
        if not tags.get("TIT2"):
            tags = parse_ogg_tags(head)
    cover = tags.pop("cover", None)
    return tags, cover


def _extended80(b):
    """AIFF 80 位扩展浮点数 -> 整数采样率"""
    try:
        exp = ((b[0] & 0x7f) << 8) | b[1]
        mant = int.from_bytes(b[2:10], "big")
        return int(mant * (2.0 ** (exp - 16383 - 63)))
    except Exception:
        return 0


def read_spec(path):
    """从文件头读取采样率 / 位深 / 声道 / 码率 / 无损标记（不依赖 ffmpeg）"""
    try:
        with open(path, "rb") as f:
            head = f.read(262144)
    except OSError:
        head = b""
    ext = os.path.splitext(path)[1].lower()
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    s = {"rate": 0, "bits": 0, "channels": 0, "bitrate": 0, "duration": 0,
         "lossless": ext in LOSSLESS_EXT, "dsd": ext in (".dsf", ".dff", ".dsd"),
         "alac": False}
    if ext in (".m4a", ".m4b", ".mp4"):
        # ALAC 的 'alac' cookie 常在 moov 中，非 faststart 文件 moov 位于尾部
        probe = head[:16384]
        try:
            if size > 262144:
                with open(path, "rb") as f:
                    f.seek(max(0, size - 131072))
                    probe += f.read(131072)
        except OSError:
            pass
        if b"alac" in probe:
            s["alac"] = True
            s["lossless"] = True
    if ext == ".wma" and b"lossless" in head[:16384].lower():
        s["lossless"] = True
    try:
        if ext == ".flac" and head[:4] == b"fLaC" and len(head) > 30:
            p = 4
            h = head[p]
            length = int.from_bytes(head[p + 1:p + 4], "big")
            body = head[p + 4:p + 4 + length]
            if (h & 0x7f) == 0 and len(body) >= 18:
                v = int.from_bytes(body[10:18], "big")
                s["rate"] = (v >> 44) & 0xfffff
                s["channels"] = ((v >> 41) & 7) + 1
                s["bits"] = ((v >> 36) & 0x1f) + 1
                total = v & ((1 << 36) - 1)
                if total and s["rate"]:
                    s["duration"] = round(total / s["rate"], 2)
                    s["bitrate"] = round(size * 8 * s["rate"] / total / 1000)
        elif ext in (".wav", ".wave") and head[:4] == b"RIFF":
            i = head.find(b"fmt ")
            if i > 0 and i + 24 <= len(head):
                s["channels"] = struct.unpack_from("<H", head, i + 10)[0]
                s["rate"] = struct.unpack_from("<I", head, i + 12)[0]
                s["bits"] = struct.unpack_from("<H", head, i + 22)[0]
                byte_rate = struct.unpack_from("<I", head, i + 16)[0]
                j = head.find(b"data", i)
                if byte_rate and j > 0 and j + 8 <= len(head):
                    s["duration"] = round(struct.unpack_from("<I", head, j + 4)[0] / byte_rate, 2)
                s["lossless"] = True
                if s["rate"] and s["bits"] and s["channels"]:
                    s["bitrate"] = round(s["rate"] * s["bits"] * s["channels"] / 1000)
        elif ext in (".aif", ".aiff", ".aifc") and head[:4] == b"FORM":
            i = head.find(b"COMM")
            if i > 0 and i + 28 <= len(head):
                s["channels"] = struct.unpack_from(">h", head, i + 8)[0]
                s["bits"] = struct.unpack_from(">h", head, i + 14)[0]
                s["rate"] = _extended80(head[i + 16:i + 26])
                frames = struct.unpack_from(">I", head, i + 10)[0]
                if frames and s["rate"]:
                    s["duration"] = round(frames / s["rate"], 2)
                s["lossless"] = True
                if s["rate"] and s["bits"] and s["channels"]:
                    s["bitrate"] = round(s["rate"] * s["bits"] * s["channels"] / 1000)
        elif ext in (".dsf", ".dff", ".dsd"):
            i = head.find(b"fmt ")
            if i > 0 and i + 40 <= len(head):
                p = i + 12
                s["channels"] = struct.unpack_from("<I", head, p + 12)[0]
                s["rate"] = struct.unpack_from("<I", head, p + 16)[0]
                s["bits"] = struct.unpack_from("<I", head, p + 20)[0] or 1
                samples = struct.unpack_from("<Q", head, p + 24)[0]
                if samples and s["rate"]:
                    s["duration"] = round(samples / s["rate"], 2)
                s["lossless"] = True
                s["dsd"] = True
            else:
                s["rate"] = 2822400
                s["bits"] = 1
        elif ext in (".mp3", ".mp2", ".mp1"):
            p = 10 + (_synchsafe(head[6:10]) if head[:3] == b"ID3" else 0)
            rates = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}
            br = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]
            for k in range(p, min(len(head) - 4, p + 65536)):
                if head[k] == 0xff and (head[k + 1] & 0xe0) == 0xe0:
                    ver = (head[k + 1] >> 3) & 3
                    layer = (head[k + 1] >> 1) & 3
                    if ver == 1 or layer == 0:
                        continue
                    ri, bi = (head[k + 2] >> 2) & 3, (head[k + 2] >> 4) & 0xf
                    if ri == 3 or bi in (0, 15):
                        continue
                    s["rate"] = rates.get(ver, [44100])[ri]
                    s["channels"] = 1 if ((head[k + 3] >> 6) & 3) == 3 else 2
                    s["bits"] = 16
                    s["bitrate"] = br[bi] if ver == 3 else br[bi] // 2
                    s["lossless"] = False
                    if s["bitrate"]:
                        s["duration"] = round(size * 8 / (s["bitrate"] * 1000), 2)
                    break
        elif ext in (".ogg", ".oga", ".opus", ".spx"):
            try:
                with open(path, "rb") as f:
                    f.seek(max(0, size - 65536))
                    tail = f.read(65536)
                k = tail.rfind(b"OggS")
                if k >= 0 and k + 14 <= len(tail):
                    granule = struct.unpack_from("<q", tail, k + 6)[0]
                    rate = 48000 if ext in (".opus", ".spx") else 0
                    if not rate:
                        vi = head.find(b"\x01vorbis")
                        if vi >= 0:
                            rate = struct.unpack_from("<I", head, vi + 12)[0]
                    if rate and 8000 <= rate <= 192000 and granule > 0:
                        s["rate"] = rate
                        s["duration"] = round(granule / rate, 2)
            except Exception:
                pass
    except Exception:
        pass
    # 无法从文件头确定的规格留空，屏幕上如实显示 "--"，不猜测
    return s


def classify_track(path, ext, size, spec):
    """区分「真音乐」与视频 / 系统音效 / 聊天语音 / 短片段"""
    low = path.lower()
    name = os.path.basename(low)
    duration = spec.get("duration", 0)
    if is_video_file(path, ext):
        return "video", "含视频轨"
    if any(k in low for k in NON_MUSIC_PATH):
        return "sfx", "系统/软件音效或聊天语音目录"
    if ext in VOICE_EXT:
        return "voice", "语音/录音格式"
    if duration and 0 < duration < 15:
        return "sfx", "时长不足 15 秒"
    if any(k in name for k in NON_MUSIC_NAME):
        return "voice", "录音/提示音文件名"
    rate = spec.get("rate") or 0
    if rate and rate <= 16000 and ext in (".wav", ".mp3", ".m4a", ".aac", ".ogg", ".aiff"):
        return "voice", "电话/语音采样率"
    br = spec.get("bitrate") or 0
    if br and 0 < br < 64 and not spec.get("lossless"):
        return "voice", "低码率语音"
    if size < 100000 and not duration:
        return "sfx", "极小音频片段"
    return "music", ""


def extract_rg_db(tags):
    """从标签提取 ReplayGain 增益（dB）。优先曲目增益，其次专辑增益。"""
    def parse(v):
        if not v:
            return None
        m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)", str(v))
        if not m:
            return None
        try:
            f = float(m.group(1))
        except ValueError:
            return None
        return round(f, 2) if -40 < f < 40 else None
    for key in ("REPLAYGAIN_TRACK_GAIN", "TXXX:replaygain_track_gain",
                "RG", "REPLAYGAIN_ALBUM_GAIN", "TXXX:replaygain_album_gain"):
        v = parse(tags.get(key))
        if v is not None:
            return v
    return None


def track_from_path(path):
    st = os.stat(path)
    ext = os.path.splitext(path)[1].lower()
    name = os.path.splitext(os.path.basename(path))[0]
    tags, _ = read_tags(path)
    spec = read_spec(path)
    duration = tags.get("duration") or spec.get("duration") or 0
    spec["duration"] = duration
    kind, reason = classify_track(path, ext, st.st_size, spec)
    title = (tags.get("TIT2") or "").strip()
    artist = (tags.get("TPE1") or "").strip()
    album = (tags.get("TALB") or "").strip()
    trkn = (tags.get("TRCK") or "").split("/")[0]
    if not title:
        # 常见的 "01 - 歌名 - 歌手" 文件名
        m = re.match(r"^\s*\d{1,3}\s*[-._]\s*(.+)$", name)
        title = (m.group(1) if m else name).strip()
    return {
        "path": path, "title": title, "artist": artist, "album": album,
        "track": trkn, "ext": ext.lstrip(".").upper(), "size": st.st_size,
        "mtime": int(st.st_mtime), "duration": duration,
        "kind": kind, "reason": reason,
        "rg": extract_rg_db(tags),
        **spec,
    }


# ---------------------------------------------------------------- 扫描

def is_link(entry):
    try:
        st = entry.stat(follow_symlinks=False)
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except Exception:
        return False


VIDEO_CHECK_EXT = {".mp4", ".m4v", ".3gp", ".mov", ".webm", ".mkv", ".mka", ".m4a", ".m4b"}


def is_video_file(path, ext):
    """MP4/MKV 容器里带视频轨的不算音乐（moov/EBML 常位于尾部，且可能距末尾数 MB）"""
    if ext not in VIDEO_CHECK_EXT:
        return False
    mp4ish = ext in (".mp4", ".m4v", ".3gp", ".mov", ".m4a", ".m4b")
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(65536)
            # 分级窗口：1MB 快筛覆盖绝大多数；大文件 moov 可能更远，再扩到 16MB 兜底。
            # 实测有 600MB 教程录屏的 vide box 落在尾部 4MB 处，只扫 1MB 会漏判。
            windows = [1048576]
            if size > 1048576:
                windows.append(16777216)
            for n in windows:
                k = min(size, n)
                f.seek(size - k)
                blob = head + f.read(k)
                if mp4ish:
                    if b"vide" in blob:
                        return True
                elif any(x in blob for x in (b"V_VP8", b"V_VP9", b"V_AV1", b"V_MPEG4",
                                             b"V_H264", b"V_THEORA", b"V_MS/VFW")):
                    return True
        return False
    except Exception:
        return False


def is_video_cache(path, ext):
    """哈希命名的视频缓存/分片（fragmented MP4）。

    vide box 既不在头部也不在尾部，内容探测抓不到；这类文件无时长、无元数据、
    文件名是 16/32 位十六进制哈希（可带 _起始_长度 分片后缀），明显不是音乐。
    放在扫描前置过滤里，保证对已入库的旧条目也能随版本升级被清掉。
    """
    if ext not in (".mp4", ".m4v", ".3gp", ".mov"):
        return False
    stem = os.path.splitext(os.path.basename(path).lower())[0]
    return bool(re.fullmatch(r"[0-9a-f]{16,}(?:_\d+_\d+)?", stem))


def scan_worker(roots):
    global LIB, PATH_MAP
    with LOCK:
        if SCAN["running"]:
            return
        SCAN.update({"running": True, "scanned": 0, "found": 0, "current": "",
                     "started": time.time(), "finished": 0, "error": "", "roots": roots,
                     "filtered": {"video": 0, "sfx": 0, "voice": 0}})
    old = dict(PATH_MAP)
    found = {}
    scanned = 0
    try:
        stack = [(r, 0) for r in roots if os.path.isdir(r)]
        while stack:
            folder, depth = stack.pop()
            with LOCK:
                SCAN["current"] = folder
            try:
                entries = list(os.scandir(folder))
            except (OSError, PermissionError):
                continue
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        nm = e.name.lower()
                        if nm in SKIP_DIRS or nm.startswith(".") or nm.startswith("$"):
                            continue
                        if depth < 14 and not is_link(e):
                            stack.append((e.path, depth + 1))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    scanned += 1
                    ext = os.path.splitext(e.name)[1].lower()
                    if ext not in AUDIO_EXT:
                        continue
                    st = e.stat()
                    if st.st_size < 16384:      # 过滤系统提示音等碎片
                        continue
                    # 视频文件与视频缓存分片都不入库（每次扫描都跑，旧条目也会按新规则复核）
                    if is_video_file(e.path, ext) or is_video_cache(e.path, ext):
                        with LOCK:
                            SCAN["filtered"]["video"] += 1
                        continue
                    key = e.path
                    prev = old.get(key)
                    if prev and prev.get("mtime") == int(st.st_mtime) and prev.get("size") == st.st_size:
                        t = prev
                    else:
                        t = track_from_path(key)
                    kind = t.get("kind", "music")
                    if kind != "music":
                        with LOCK:
                            SCAN["filtered"][kind] = SCAN["filtered"].get(kind, 0) + 1
                    found[key] = t
                    with LOCK:
                        SCAN["scanned"] = scanned
                        SCAN["found"] = len(found)
                        LIB = list(found.values())
                        for i, t2 in enumerate(LIB):
                            t2["id"] = i
                except (OSError, PermissionError, ValueError):
                    continue
                except Exception:
                    continue
            if scanned > 600000:
                break
        items = sorted(found.values(), key=lambda t: (t["album"].lower(), t["track"].zfill(4) if t["track"].isdigit() else "9999", t["title"].lower()))
        for i, t in enumerate(items):
            t["id"] = i
        with LOCK:
            LIB = items
            PATH_MAP = {t["path"]: t for t in LIB}
            SCAN.update({"running": False, "found": len(items), "scanned": scanned,
                         "finished": time.time(), "current": ""})
        save_index()
        print(f"[扫描完成] 共检查 {scanned} 个文件，找到 {len(items)} 首音乐")
    except Exception as e:
        traceback.print_exc()
        with LOCK:
            SCAN.update({"running": False, "finished": time.time(), "error": str(e)})


def start_scan(roots=None):
    if roots is None:
        roots = CONFIG.get("roots") or [os.path.expanduser("~")]
    r = threading.Thread(target=scan_worker, args=(list(roots),), daemon=True)
    r.start()
    return r


# ---------------------------------------------------------------- ffmpeg

def find_ffmpeg(refresh=False):
    global FFMPEG
    if FFMPEG and not refresh and os.path.isfile(FFMPEG):
        return FFMPEG
    p = shutil.which("ffmpeg")
    if not p:
        for c in (os.path.join(ROOT, "ffmpeg.exe"), os.path.join(ROOT, "bin", "ffmpeg.exe"),
                  os.path.join(BUNDLE, "ffmpeg.exe"), os.path.join(BUNDLE, "bin", "ffmpeg.exe")):
            if os.path.isfile(c):
                p = c
                break
    if not p:
        try:
            import imageio_ffmpeg
            p = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            p = None
    FFMPEG = p
    return p


def _set_install_log(text):
    with LOCK:
        INSTALL["log"] = text[-1500:]


def download_portable_ffmpeg():
    """从 PyPI 镜像下载 imageio-ffmpeg 的 Windows wheel，解出 ffmpeg.exe 放到本程序 bin/ 目录。
    不改动系统 Python 环境，可直接使用，也可整个目录拷走。"""
    import zipfile
    from urllib.parse import urljoin
    urls = []
    pages = [
        ("https://mirrors.aliyun.com/pypi/simple/imageio-ffmpeg/", "html"),
        ("https://pypi.tuna.tsinghua.edu.cn/simple/imageio-ffmpeg/", "html"),
        ("https://pypi.org/pypi/imageio-ffmpeg/json", "json"),
    ]
    for page, kind in pages:
        try:
            _set_install_log("正在查询下载源：" + page)
            raw = urllib.request.urlopen(page, timeout=20).read()
            if kind == "html":
                for href in re.findall(r'href="([^"]+)"', raw.decode("utf-8", "replace")):
                    if "win_amd64.whl" in href:
                        urls.append(urljoin(page, href))
            else:
                for f in json.loads(raw).get("urls", []):
                    if f["filename"].endswith("win_amd64.whl"):
                        urls.append(f["url"])
        except Exception as e:
            _set_install_log("下载源不可用：" + page + " -> " + str(e))
        if len(urls) >= 3:
            break
    if not urls:
        return None
    out = os.path.join(ROOT, "bin", "ffmpeg.exe")
    for u in urls[:4]:
        try:
            _set_install_log("正在下载便携解码引擎（约 37 MB）…")
            data = urllib.request.urlopen(u, timeout=240).read()
            _set_install_log("下载完成 %.1f MB，正在解压…" % (len(data) / 1048576))
            z = zipfile.ZipFile(io.BytesIO(data))
            exes = [n for n in z.namelist() if n.lower().endswith(".exe") and "binaries" in n.lower()]
            if not exes:
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            tmp = out + ".tmp"
            with z.open(exes[0]) as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.replace(tmp, out)
            chk = subprocess.run([out, "-version"], capture_output=True, text=True, timeout=20)
            if chk.returncode == 0:
                _set_install_log("解码引擎就绪：" + out)
                return out
        except Exception as e:
            _set_install_log("该下载源失败：" + str(e))
            try:
                if os.path.isfile(out + ".tmp"):
                    os.remove(out + ".tmp")
            except Exception:
                pass
    return None


def install_ffmpeg_worker():
    with LOCK:
        INSTALL.update({"running": True, "ok": False, "log": "正在准备便携解码引擎…", "done": False})
    ff = download_portable_ffmpeg()
    if not ff:
        _set_install_log("镜像下载失败，尝试通过 pip 安装 imageio-ffmpeg …")
        for idx in ("https://mirrors.aliyun.com/pypi/simple/",
                    "https://pypi.org/simple/"):
            try:
                p = subprocess.run([sys.executable, "-m", "pip", "install", "-i", idx,
                                    "--disable-pip-version-check", "imageio-ffmpeg"],
                                   capture_output=True, text=True, timeout=300,
                                   encoding="utf-8", errors="replace")
                _set_install_log(((p.stdout or "") + (p.stderr or ""))[-1000:])
                if p.returncode == 0:
                    break
            except Exception as e:
                _set_install_log(str(e))
    ff = find_ffmpeg(refresh=True)
    ok = bool(ff)
    with LOCK:
        INSTALL.update({"running": False, "ok": ok, "done": True,
                        "log": (("解码引擎就绪：" + str(ff)) if ok else
                                (INSTALL["log"] + "\n安装失败，可手动把 ffmpeg.exe 放到本程序 bin/ 目录"))[-1500:]})


def probe_info(ff, src):
    """读取源采样率与总时长（-i 探测，不做解码）"""
    rate, dur = 0, 0.0
    try:
        p = subprocess.run([ff, "-hide_banner", "-i", src], capture_output=True,
                           text=True, timeout=30, encoding="utf-8", errors="replace")
        err = p.stderr or ""
        m = re.search(r"Audio:.*?(\d{4,7}) Hz", err)
        if m:
            rate = int(m.group(1))
        d = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
        if d:
            dur = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3))
    except Exception:
        pass
    return rate, dur


def run_ffmpeg(cmd, key, total_dur):
    """执行转码并实时回报进度；DSD 等大文件转码时前端能看到百分比"""
    full = list(cmd) + ["-progress", "pipe:1", "-nostats"]
    p = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace")
    errs = []

    def drain():
        try:
            for line in p.stderr:
                errs.append(line)
        except Exception:
            pass

    t = threading.Thread(target=drain, daemon=True)
    t.start()
    try:
        for line in p.stdout:
            line = line.strip()
            sec = 0
            try:
                if line.startswith("out_time_us="):
                    sec = float(line.split("=", 1)[1]) / 1e6
                elif line.startswith("out_time_ms="):
                    sec = float(line.split("=", 1)[1]) / 1e6   # ffmpeg 此字段实际为微秒
                elif line.startswith("out_time="):
                    mm = re.match(r"out_time=(\d+):(\d+):([\d.]+)", line)
                    if mm:
                        sec = int(mm.group(1)) * 3600 + int(mm.group(2)) * 60 + float(mm.group(3))
            except (ValueError, IndexError):
                sec = 0
            if total_dur > 0 and sec > 0:
                pct = max(0, min(99, int(sec / total_dur * 100)))
                with LOCK:
                    if key in JOBS and pct > JOBS[key].get("progress", 0):
                        JOBS[key]["progress"] = pct
        p.wait(timeout=900)
        rc = p.returncode
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        errs.append("转码超时")
        rc = -9
    except OSError as e:
        p.kill()
        p.wait()
        errs.append(str(e))
        rc = -1
    finally:
        try:
            t.join(timeout=2)
        except Exception:
            pass
    return rc, ("".join(errs)).strip()[-500:]


def convert_worker(key, src, out, mode="lossless", cap=0):
    """默认转 FLAC 且保留原始位深/采样率；只有明确要求 cap 时才降采样。"""
    ff = find_ffmpeg()
    ext = os.path.splitext(src)[1].lower()
    rate, total_dur = probe_info(ff, src)
    tmp = out + ".part"
    head = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", src,
            "-vn", "-map_metadata", "-1"]

    def lossless_cmd(target, conservative=False):
        c = list(head) + ["-c:a", "flac", "-compression_level", "5"]
        if conservative:                      # 最后兜底：48kHz/16bit 保证能播
            c += ["-ac", "2", "-ar", "48000", "-sample_fmt", "s16"]
        elif ext in (".dsf", ".dff", ".dsd"):
            # DSD -> 24bit/88.2k PCM FLAC（浏览器无法直接解码 DSD）
            c += ["-ac", "2", "-ar", "88200", "-sample_fmt", "s32"]
        elif cap and rate > cap:              # 浏览器解不了超高采样率时的降级重试
            c += ["-ar", str(cap)]
        return c + ["-f", "flac", "-y", target]

    def compat_cmd(target):
        return list(head) + ["-ac", "2", "-c:a", "libmp3lame", "-b:a", "320k",
                             "-f", "mp3", "-y", target]

    attempts = ([compat_cmd, lambda t: lossless_cmd(t, True), lambda t: lossless_cmd(t, False)]
                if mode == "compat" else
                [lambda t: lossless_cmd(t, False), lambda t: lossless_cmd(t, True)])
    last_err, done_out = "", ""
    try:
        for i, build in enumerate(attempts):
            target = tmp + (".flac" if mode == "lossless" or i > 0 else ".mp3")
            rc, err = run_ffmpeg(build(target), key, total_dur)
            if rc == 0 and os.path.isfile(target) and os.path.getsize(target) > 4096:
                final = out[:-4] + os.path.splitext(target)[1] if target.endswith(".flac") and out.endswith(".mp3") else out
                os.replace(target, final)
                done_out = final
                break
            last_err = err or "ffmpeg 转码失败"
        if not done_out:
            raise RuntimeError(last_err or "无法解码该文件")
        with LOCK:
            JOBS[key] = {"status": "done", "error": "", "mode": mode, "cap": cap,
                         "progress": 100, "out": done_out,
                         "started": JOBS.get(key, {}).get("started", time.time())}
    except Exception as e:
        with LOCK:
            JOBS[key] = {"status": "error", "error": str(e), "mode": mode, "cap": cap,
                         "progress": 0, "out": "",
                         "started": JOBS.get(key, {}).get("started", time.time())}
    finally:
        for suffix in (".flac", ".mp3"):
            try:
                if os.path.isfile(tmp + suffix):
                    os.remove(tmp + suffix)
            except Exception:
                pass


def resolve(track, force=False, mode="lossless", cap=0):
    """返回可直接播放的 URL，或启动无损转码任务（cap 用于兼容降级重试）"""
    cap = int(cap or 0)
    path = track["path"]
    ext = os.path.splitext(path)[1].lower()
    # ReplayGain：索引里没有、或文件 mtime 变了（如 foobar2000 刚写入增益）时重读标签，
    # 结果缓存回内存曲库（含负结果，避免每次播放都读盘）
    try:
        mtime_now = int(os.path.getmtime(path))
    except OSError:
        mtime_now = None
    if "rg" in track and (mtime_now is None or mtime_now == track.get("mtime")):
        rg = track["rg"]
    else:
        try:
            tags, _ = read_tags(path)
            rg = extract_rg_db(tags)
        except Exception:
            rg = None
        try:
            track["rg"] = rg
        except Exception:
            pass
    # ALAC 虽在 .m4a 容器里，Chromium 不支持，直接走无损 FLAC 转换
    need_convert = force or ext not in NATIVE_EXT or bool(track.get("alac"))
    key = hashlib.md5((path + "|" + str(track.get("mtime", "")) +
                       ("|" + mode + "|" + str(cap) if need_convert else "")).encode("utf-8", "replace")).hexdigest()
    if not need_convert and cap == 0:
        token = hashlib.md5(("direct|" + key).encode()).hexdigest()[:20]
        put_token(token, path)
        return {"ready": True, "url": "/api/stream?token=" + token, "native": True, "rg": rg}
    need_convert = True
    out = os.path.join(CACHE, key + (".mp3" if mode == "compat" else ".flac"))
    with LOCK:
        job = dict(JOBS.get(key, {}))
    if job.get("status") == "done" and job.get("out") and os.path.isfile(job["out"]):
        out = job["out"]
    if os.path.isfile(out) and os.path.getsize(out) > 4096:
        touch_cache(out)
        token = hashlib.md5(("cache|" + out).encode()).hexdigest()[:20]
        put_token(token, out)
        return {"ready": True, "url": "/api/stream?token=" + token, "native": False, "cap": cap, "rg": rg}
    if not find_ffmpeg():
        return {"ready": False, "error": "no_ffmpeg",
                "message": "此格式浏览器无法直接解码，需安装解码引擎（转 FLAC 无损，不降质）"}
    prune_cache()      # 即将写入新缓存：超限时先淘汰旧文件
    with LOCK:
        cur = JOBS.get(key)
        if not cur or cur["status"] == "error":
            JOBS[key] = {"status": "running", "error": "", "mode": mode, "cap": cap,
                         "progress": 0, "started": time.time(), "out": ""}
            threading.Thread(target=convert_worker,
                             args=(key, path, out, mode, cap), daemon=True).start()
    return {"ready": False, "converting": True, "key": key, "mode": mode, "cap": cap, "rg": rg}


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DenonDeck/1.0"

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _bytes(self, data, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self):
        n = int(self.headers.get("Content-Length", "0") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def _serve_file(self, path, ctype, head_only=False):
        try:
            size = os.path.getsize(path)
        except OSError:
            self._json({"error": "file not found"}, 404)
            return
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)", rng.strip()) if rng else None
        if m:
            a, b = m.group(1), m.group(2)
            if a:
                start = int(a)
                if b:
                    end = min(int(b), size - 1)
            elif b:
                start = max(0, size - int(b))
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */" + str(size))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-cache")
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        if head_only or self.command == "HEAD":
            return
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _static(self, rel):
        rel = rel.lstrip("/") or "index.html"
        path = os.path.normpath(os.path.join(STATIC, rel))
        # 必须用 separator 边界判断，否则 STATIC="../static" 式前缀可穿越到同级目录（如 static_evil）
        if not (path == STATIC or path.startswith(STATIC + os.sep)) or not os.path.isfile(path):
            self._bytes(b"Not Found", "text/plain; charset=utf-8", 404)
            return
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._serve_file(path, ctype)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path
        try:
            if p == "/api/status":
                with LOCK:
                    total = len(LIB)
                    music_total = sum(1 for t in LIB if t.get("kind", "music") == "music")
                    scan = dict(SCAN)
                    install = dict(INSTALL)
                cache_bytes, cache_files = cache_usage()
                try:
                    cache_limit = float(CONFIG.get("cache_limit_gb", 2.0))
                except (ValueError, TypeError):
                    cache_limit = 2.0
                self._json({"scanning": scan["running"], "scanned": scan["scanned"],
                            "found": scan["found"], "total": total, "music_total": music_total,
                            "current": scan["current"], "filtered": scan.get("filtered", {}),
                            "error": scan["error"], "roots": scan["roots"], "cache_bytes": cache_bytes,
                            "cache_files": cache_files, "cache_limit_gb": cache_limit,
                            "ffmpeg": bool(find_ffmpeg()), "install": install,
                            "external_player": find_external_player()})
            elif p == "/api/config":
                self._json({"config": CONFIG, "drives": [d + ":\\" for d in string.ascii_uppercase
                                                        if os.path.isdir(d + ":\\")]})
            elif p == "/api/tracks":
                term = (q.get("q", [""])[0] or "").strip().lower()
                fmt = (q.get("format", [""])[0] or "").strip().lower()
                include = q.get("include", ["music"])[0]
                with LOCK:
                    items = [dict(t) for t in LIB]
                if include != "all":
                    items = [t for t in items if t.get("kind", "music") == "music"]
                base_items = list(items)
                if term:
                    items = [t for t in items if term in (t["title"] + " " + t["artist"] + " " + t["album"] + " " + t["path"]).lower()]
                if fmt:
                    items = [t for t in items if t["ext"].lower() == fmt]
                total = len(items)
                offset = int(q.get("offset", ["0"])[0] or 0)
                limit = min(int(q.get("limit", ["4000"])[0] or 4000), 20000)
                formats = {}
                for t in base_items:
                    formats[t["ext"]] = formats.get(t["ext"], 0) + 1
                self._json({"total": total, "items": items[offset:offset + limit],
                            "formats": formats, "include": include})
            elif p == "/api/stream":
                token = q.get("token", [""])[0]
                with LOCK:
                    entry = TOKENS.get(token)
                    if entry and time.time() - entry[1] > TOKEN_TTL:   # 长期未访问才失效
                        TOKENS.pop(token, None)
                        entry = None
                    if entry:
                        TOKENS[token] = (entry[0], time.time())        # 滑动续期：播/暂停很久后 seek 仍可用
                    path = entry[0] if entry else None
                if not path or not os.path.isfile(path):
                    self._json({"error": "invalid token"}, 404)
                    return
                if os.path.dirname(path) == CACHE:   # 转码缓存被实际播放 → 刷新 LRU
                    touch_cache(path)
                ctype = MIME.get(os.path.splitext(path)[1].lower(), "audio/mpeg")
                self._serve_file(path, ctype)
            elif p == "/api/job":
                key = q.get("key", [""])[0]
                with LOCK:
                    job = dict(JOBS.get(key, {"status": "unknown", "error": ""}))
                if job["status"] == "done" and job.get("out"):
                    token = hashlib.md5(("cache|" + key).encode()).hexdigest()[:20]
                    put_token(token, job["out"])
                    job["url"] = "/api/stream?token=" + token
                    job["ready"] = True
                self._json(job)
            elif p == "/api/cover":
                try:
                    tid = int(q.get("id", ["-1"])[0])
                    with LOCK:
                        t = LIB[tid] if 0 <= tid < len(LIB) else None
                    if not t:
                        self._bytes(b"", "image/png", 404)
                        return
                    ck = (t["path"], t["mtime"])
                    if ck in COVER_CACHE:
                        mime, pic = COVER_CACHE[ck]
                    else:
                        _, cover = read_tags(t["path"])
                        if not cover:
                            self._bytes(b"", "image/png", 404)
                            return
                        mime, pic = cover
                        if len(COVER_CACHE) > 40:
                            COVER_CACHE.clear()
                        COVER_CACHE[ck] = (mime, pic)
                    self._bytes(pic, mime)
                except Exception:
                    self._bytes(b"", "image/png", 404)
            elif p.startswith("/api/"):
                self._json({"error": "unknown api"}, 404)
            else:
                self._static(p if p != "/" else "/index.html")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            traceback.print_exc()
            try:
                self._json({"error": str(e)}, 500)
            except Exception:
                pass

    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        body = self._body()
        try:
            if p == "/api/scan":
                roots = body.get("roots") or CONFIG.get("roots")
                if roots:
                    CONFIG["roots"] = list(roots)
                    save_config(CONFIG)
                start_scan(roots)
                self._json({"ok": True, "roots": roots})
            elif p == "/api/config":
                if isinstance(body.get("roots"), list):
                    CONFIG["roots"] = [str(x) for x in body["roots"] if x]
                if "auto_scan" in body:
                    CONFIG["auto_scan"] = bool(body["auto_scan"])
                if "external_player" in body:
                    CONFIG["external_player"] = str(body["external_player"] or "").strip().strip('"')
                if "cache_limit_gb" in body:
                    try:
                        v = float(body["cache_limit_gb"])
                        CONFIG["cache_limit_gb"] = max(0, min(50, v))   # 0=不限；上限 50GB
                    except (ValueError, TypeError):
                        pass
                save_config(CONFIG)
                if "cache_limit_gb" in body:
                    prune_cache()   # 调低上限后立即回收
                self._json({"ok": True, "config": CONFIG})
            elif p == "/api/resolve":
                tid = int(body.get("id", -1))
                with LOCK:
                    t = LIB[tid] if 0 <= tid < len(LIB) else None
                if not t:
                    self._json({"error": "track not found"}, 404)
                    return
                self._json(resolve(t, force=bool(body.get("force")),
                                   mode=body.get("mode") or "lossless",
                                   cap=int(body.get("cap", 0) or 0)))
            elif p == "/api/install_ffmpeg":
                if not INSTALL["running"]:
                    threading.Thread(target=install_ffmpeg_worker, daemon=True).start()
                self._json({"ok": True, "running": True})
            elif p == "/api/duration":
                tid = int(body.get("id", -1))
                dur = float(body.get("duration", 0) or 0)
                with LOCK:
                    if 0 <= tid < len(LIB) and dur > 0:
                        LIB[tid]["duration"] = round(dur, 2)
                self._json({"ok": True})
            elif p == "/api/open_folder":
                tid = int(body.get("id", -1))
                with LOCK:
                    t = LIB[tid] if 0 <= tid < len(LIB) else None
                if t and os.name == "nt":
                    target = os.path.normpath(t["path"])
                    # /select,<路径> 会在资源管理器中打开所在目录并选中文件
                    subprocess.Popen(["explorer", "/select," + target])
                elif t:
                    subprocess.Popen(["xdg-open", os.path.dirname(t["path"])])
                self._json({"ok": True, "path": t["path"] if t else ""})
            elif p == "/api/open_external":
                # DSD 交给 foobar2000 可走 ASIO/WASAPI + DoP / native DSD 原生输出
                tid = int(body.get("id", -1))
                with LOCK:
                    t = LIB[tid] if 0 <= tid < len(LIB) else None
                exe = find_external_player()
                if t and exe:
                    subprocess.Popen([exe, t["path"]])
                elif t and os.name == "nt":
                    os.startfile(t["path"])
                elif t:
                    subprocess.Popen(["xdg-open", t["path"]])
                self._json({"ok": True, "player": exe or "system",
                            "path": t["path"] if t else ""})
            elif p == "/api/clear_cache":
                freed, count = 0, 0
                for n in os.listdir(CACHE):
                    fp = os.path.join(CACHE, n)
                    if os.path.isfile(fp) and n.lower().endswith((".flac", ".mp3", ".part.flac", ".part.mp3")):
                        try:
                            freed += os.path.getsize(fp)
                            os.remove(fp)
                            count += 1
                        except OSError:
                            pass
                with LOCK:
                    JOBS.clear()
                self._json({"ok": True, "files": count, "freed": freed})
            else:
                self._json({"error": "unknown api"}, 404)
        except Exception as e:
            traceback.print_exc()
            self._json({"error": str(e)}, 500)


def open_browser(url):
    """优先以 Edge/Chrome 应用模式打开：无标签栏、无地址栏，像独立桌面程序。"""
    if os.environ.get("CD_NO_BROWSER") == "1":   # 自动化测试/静默模式不弹窗
        return
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for exe in candidates:
        if os.path.isfile(exe):
            try:
                subprocess.Popen(
                    [exe, "--new-window", "--app=" + url, "--window-size=1180,780"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                )
                return
            except Exception:
                pass
    webbrowser.open(url)


def main():
    # 已有实例在运行时，只打开浏览器，不重复启动 / 重复全盘扫描
    try:
        # 绕过系统代理：部分环境代理会拦截 127.0.0.1 并返回 502，导致单实例检测失效
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with local.open(f"http://127.0.0.1:{PORT_START}/api/status", timeout=0.6) as r:
            if "scanning" in json.loads(r.read()):
                print("已有播放器实例在运行，直接打开浏览器")
                open_browser(f"http://127.0.0.1:{PORT_START}/")
                return "already-running"
    except Exception:
        pass
    load_index()
    try:
        freed, n = prune_cache()      # 启动时回收历史遗留的超限缓存
        if n:
            print(f"  缓存超限：已清理 {n} 个文件，释放 {freed / 1048576:.0f} MB")
    except Exception:
        pass
    print("=" * 62)
    print("  磁带机 Cassette Deck  |  本地服务")
    print("=" * 62)
    print(f"  已索引音乐: {len(LIB)} 首")
    port = PORT_START
    httpd = None
    for p in range(PORT_START, PORT_START + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError:
            continue
    if not httpd:
        print("端口全部被占用，无法启动")
        return "port-busy"
    url = f"http://127.0.0.1:{port}/"
    print(f"  服务地址: {url}")
    print(f"  扫描范围: {', '.join(CONFIG.get('roots', []))}")
    print("  关闭窗口即可停止服务")
    print("=" * 62)
    # 首次运行（索引为空）自动全盘扫描；之后秒开，需要刷新时点「重新扫描全盘」
    if CONFIG.get("auto_scan", True) and not LIB:
        start_scan()
    threading.Timer(0.8, lambda: open_browser(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            save_index()
        except Exception:
            pass
    return "stopped"


if __name__ == "__main__":
    main()
