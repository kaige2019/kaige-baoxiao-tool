# -*- coding: utf-8 -*-
"""凯哥报销小工具 · 桌面版

- 图片 / PDF 批量排版打印，发票专用尺寸，拖拽排序，一键打印或导出 PDF
- 打包为单文件 exe，无控制台窗口
- 支持 GitHub 在线检查更新与自替换升级
"""
import hashlib
import http.server
import json
import mimetypes
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from pathlib import Path

import webview

# 无控制台窗口：把异常落盘，便于排查
def _log_path():
    try:
        d = Path(tempfile.gettempdir()) / "KaigeBaoxiao"
        d.mkdir(parents=True, exist_ok=True)
        return d / "error.log"
    except Exception:
        return Path(os.path.expanduser("~/KaigeBaoxiao-error.log"))


try:
    import ctypes

    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)
except Exception:
    pass


def _log(msg):
    try:
        with open(_log_path(), "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass

APP_NAME = "凯哥报销小工具"
VERSION = "2.0.1"

GITHUB_OWNER = "kaige2019"
GITHUB_REPO = "kaige-baoxiao-tool"
REPO_URL = "https://github.com/%s/%s" % (GITHUB_OWNER, GITHUB_REPO)
# 国内 raw.githubusercontent 常被拦截，改用 GitHub Contents API（实测可达），
# 返回的是 base64 包装，fetch_json 会自动还原
DEFAULT_UPDATE_URL = ("https://api.github.com/repos/%s/%s/contents/version.json"
                      % (GITHUB_OWNER, GITHUB_REPO))

IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif",
           ".svg", ".ico", ".tif", ".tiff"}

PAPER = {"A4": (210.0, 297.0), "A3": (297.0, 420.0), "A5": (148.0, 210.0),
         "B5": (176.0, 250.0), "Letter": (215.9, 279.4), "发票 240×140": (240.0, 140.0)}
RATIO = {"auto": 0, "1:1": 1.0, "4:3": 0.75, "3:4": 4 / 3, "3:2": 2 / 3,
         "2:3": 1.5, "16:9": 0.5625, "9:16": 16 / 9}

DEFAULT_SETTINGS = {"paper": "A4", "custom_w": 240, "custom_h": 140,
                    "orient": "portrait", "cols": 3, "ratio": "1:1",
                    "gap": 4, "margin": 10, "fit": "contain",
                    "border": True, "name": False, "pagenum": True,
                    "mode": "image"}

PDF_DPI = 200
PAGE_READY = False


# ---------------------------------------------------------------- 路径
def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def res_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", app_dir()))
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    d = app_dir()
    try:
        probe = d / ".write_test"
        probe.write_text("1", encoding="utf-8")
        probe.unlink()
        return d
    except Exception:
        p = Path(os.environ.get("APPDATA", str(Path.home()))) / "KaigeBaoxiao"
        p.mkdir(parents=True, exist_ok=True)
        return p


def work_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "KaigeBaoxiao"
    d.mkdir(parents=True, exist_ok=True)
    return d


CFG_PATH = data_dir() / "config.json"


def load_cfg() -> dict:
    cfg = {"update_url": DEFAULT_UPDATE_URL, "auto_check": True,
           "settings": dict(DEFAULT_SETTINGS)}
    try:
        raw = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        if isinstance(raw.get("settings"), dict):
            cfg["settings"].update(raw["settings"])
        for k in ("update_url", "auto_check"):
            if k in raw and raw[k]:
                cfg[k] = raw[k]
    except Exception:
        pass
    return cfg


def save_cfg(cfg: dict) -> None:
    try:
        CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------- 本地文件服务
HTTP_PORT = 0
PRINT_CACHE = {}


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_VERSION = "2.0.1"

    def log_message(self, *args):
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=600")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/i":
            raw = urllib.parse.parse_qs(u.query).get("p", [""])[0]
            try:
                fp = Path(raw)
                if fp.is_file():
                    ctype = mimetypes.guess_type(fp.name)[0] or "application/octet-stream"
                    if fp.suffix.lower() == ".svg":
                        ctype = "image/svg+xml"
                    self._send(200, fp.read_bytes(), ctype)
                    return
            except Exception:
                pass
            self._send(404, b"not found")
            return

        if u.path.startswith("/print/"):
            html = PRINT_CACHE.get(u.path[len("/print/"):])
            if html:
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            else:
                self._send(404, b"expired")
            return

        if u.path == "/health":
            self._send(200, b"ok")
            return

        self._send(404, b"not found")


def start_server():
    global HTTP_PORT
    if HTTP_PORT:
        return HTTP_PORT
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.daemon_threads = True
    HTTP_PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return HTTP_PORT


def file_url(path: str) -> str:
    return "http://127.0.0.1:%d/i?p=%s" % (HTTP_PORT, urllib.parse.quote(path, safe=""))


# ---------------------------------------------------------------- 扫描
def scan_images(paths):
    files, seen = [], set()
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            if p.suffix.lower() in IMG_EXT:
                files.append(p)
            continue
        if not p.is_dir():
            continue
        for root, _dirs, names in os.walk(str(p)):
            for n in names:
                if Path(n).suffix.lower() in IMG_EXT:
                    fp = Path(root) / n
                    key = str(fp).lower()
                    if key not in seen:
                        seen.add(key)
                        files.append(fp)
    files.sort(key=lambda x: (str(x.parent).lower(), x.name.lower()))
    out = []
    for fp in files:
        try:
            st = fp.stat()
        except OSError:
            continue
        out.append({"kind": "image", "path": str(fp), "name": fp.name, "page": 1, "pages": 1,
                    "size": st.st_size, "mtime": int(st.st_mtime), "url": file_url(str(fp))})
    return out


def scan_pdfs(paths):
    files, seen = [], set()
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            if p.suffix.lower() == ".pdf":
                files.append(p)
            continue
        if not p.is_dir():
            continue
        for root, _dirs, names in os.walk(str(p)):
            for n in names:
                if n.lower().endswith(".pdf"):
                    fp = Path(root) / n
                    key = str(fp).lower()
                    if key not in seen:
                        seen.add(key)
                        files.append(fp)
    files.sort(key=lambda x: (str(x.parent).lower(), x.name.lower()))
    out = []
    for fp in files:
        try:
            st = fp.stat()
            pages = pdf_page_count(str(fp))
        except Exception:
            continue
        out.append({"kind": "pdf", "path": str(fp), "name": fp.name, "page": 1,
                    "pages": pages, "size": st.st_size, "mtime": int(st.st_mtime), "url": ""})
    return out


def pdf_page_count(path):
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(path))
        try:
            return len(pdf)
        finally:
            pdf.close()
    except Exception:
        return 1


def pdf_cache_dir() -> Path:
    d = work_dir() / "pdfcache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def clean_pdf_cache(days=3):
    try:
        limit = time.time() - days * 86400
        for f in pdf_cache_dir().iterdir():
            try:
                if f.is_file() and f.stat().st_mtime < limit:
                    f.unlink()
            except OSError:
                pass
    except Exception:
        pass


def render_pdf(path, dpi=PDF_DPI):
    """把 PDF 每一页渲染成 PNG，返回可排版的条目。"""
    import pypdfium2 as pdfium

    p = Path(path)
    key = hashlib.sha1(("%s|%s" % (p, p.stat().st_mtime)).encode("utf-8")).hexdigest()[:10]
    items = []
    pdf = pdfium.PdfDocument(str(p))
    try:
        total = len(pdf)
        for i in range(total):
            out = pdf_cache_dir() / ("%s_%02d.png" % (key, i + 1))
            if not out.exists():
                page = pdf[i]
                try:
                    img = page.render(scale=dpi / 72.0).to_pil()
                    img.save(str(out), "PNG", optimize=False)
                finally:
                    page.close()
            items.append({"kind": "pdf", "path": str(p), "name": p.name,
                          "page": i + 1, "pages": total, "size": p.stat().st_size,
                          "mtime": int(p.stat().st_mtime), "url": file_url(str(out))})
    finally:
        pdf.close()
    return items


# ---------------------------------------------------------------- 版式
def paper_size(s: dict):
    name = s.get("paper", "A4")
    if name == "自定义":
        try:
            w = float(s.get("custom_w") or 240)
            h = float(s.get("custom_h") or 140)
        except (TypeError, ValueError):
            w, h = 240.0, 140.0
        return max(20.0, min(2000.0, w)), max(20.0, min(2000.0, h))
    return PAPER.get(name, PAPER["A4"])


def layout(s: dict) -> dict:
    pw, ph = paper_size(s)
    if s.get("orient") == "landscape":
        pw, ph = ph, pw
    cols = max(1, min(8, int(s.get("cols", 3) or 1)))
    gap = float(s.get("gap", 4) or 0)
    margin = float(s.get("margin", 10) or 0)
    cw = (pw - margin * 2 - gap * (cols - 1)) / cols
    foot = 6.0 if s.get("pagenum", True) else 0.0
    content_h = ph - margin * 2 - foot

    ratio = s.get("ratio", "1:1")
    if ratio == "auto":
        ch = content_h
        rows = 1
    else:
        ch = cw * RATIO.get(ratio, 1.0)
        rows = max(1, int((content_h + gap) // (ch + gap)))

    return {"pw": pw, "ph": ph, "cw": cw, "ch": ch, "cols": cols, "rows": rows,
            "per": cols * rows, "gap": gap, "margin": margin,
            "content_h": max(ch, content_h)}


def fmt_num(v):
    return ("%.1f" % v).rstrip("0").rstrip(".")


def item_label(it):
    if it.get("pages", 1) and it["pages"] > 1:
        return "%s %d/%d" % (it.get("name", ""), it.get("page", 1), it["pages"])
    return it.get("name", "")


def escape(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


# ---------------------------------------------------------------- 打印页
def build_print_html(items, s: dict) -> str:
    L = layout(s)
    total = len(items)
    pages = [items[i:i + L["per"]] for i in range(0, total, L["per"])] if total else []
    border = "1px solid #dbe0e7" if s.get("border", True) else "none"
    fit = "cover" if s.get("fit") == "cover" else "contain"
    show_name = bool(s.get("name"))
    body = []
    for pi, page in enumerate(pages):
        cells = []
        for im in page:
            name_html = ('<div style="font-size:%smm;color:#6b7280;text-align:center;'
                         'padding-top:0.9mm;white-space:nowrap;overflow:hidden;'
                         'text-overflow:ellipsis;line-height:1.2">%s</div>'
                         % (fmt_num(L["cw"] / 18), escape(item_label(im)))) if show_name else ""
            cells.append(
                '<div style="height:%smm;display:flex;flex-direction:column;overflow:hidden">'
                '<div style="flex:1;min-height:0;display:flex;align-items:center;justify-content:center;'
                'overflow:hidden;background:#fff;border:%s">'
                '<img src="%s" style="width:100%%;height:100%%;object-fit:%s;display:block">'
                '</div>%s</div>'
                % (fmt_num(L["ch"]), border, im.get("url", ""), fit, name_html))
        pnum = ('<div style="position:absolute;left:0;right:0;bottom:4mm;text-align:center;'
                'font-size:3mm;color:#9aa2ad">%d / %d</div>' % (pi + 1, len(pages))) \
            if s.get("pagenum", True) else ""
        body.append(
            '<div class="page" style="width:%smm;height:%smm;padding:%smm">'
            '<div style="display:grid;grid-template-columns:repeat(%d,1fr);gap:%smm;height:%smm;align-content:start">%s</div>'
            '%s</div>'
            % (fmt_num(L["pw"]), fmt_num(L["ph"]), fmt_num(L["margin"]), L["cols"],
               fmt_num(L["gap"]), fmt_num(L["content_h"]), "".join(cells), pnum))

    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>%(title)s · 打印预览</title>
<style>
@page{size:%(pw)smm %(ph)smm;margin:0}
*{box-sizing:border-box}
html,body{margin:0;background:#8b9198;font:13px/1.5 "Microsoft YaHei",system-ui,sans-serif;color:#111}
.bar{position:sticky;top:0;z-index:9;display:flex;align-items:center;gap:12px;padding:10px 16px;
     background:#fff;border-bottom:1px solid #e2e6ec;font-size:13px;color:#555}
.bar b{color:#111}
.bar button{margin-left:auto;height:32px;padding:0 16px;border:0;border-radius:8px;
            background:#2a6cf0;color:#fff;font:inherit;cursor:pointer}
.page{position:relative;background:#fff;margin:16px auto;box-shadow:0 6px 22px rgba(16,24,40,.25)}
@media print{body{background:#fff}.bar{display:none}
  .page{margin:0;box-shadow:none;page-break-after:always;break-after:page}
  .page:last-child{page-break-after:auto;break-after:auto}
  img{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
</style></head><body>
<div class="bar"><b>打印预览</b><span>%(n)d 页 · %(c)d 项 · 纸张 %(size)s</span>
<button onclick="window.print()">打印 / 另存为 PDF</button></div>
%(body)s
<script>
window.addEventListener('load',function(){
  setTimeout(function(){ try{ window.print(); }catch(e){} }, 500);
});
</script>
</body></html>""" % {"title": APP_NAME, "pw": fmt_num(L["pw"]), "ph": fmt_num(L["ph"]),
                    "n": len(pages), "c": total,
                    "size": "%s×%smm" % (fmt_num(L["pw"]), fmt_num(L["ph"])),
                    "body": "\n".join(body)}


# ---------------------------------------------------------------- 升级
def vkey(v):
    out = []
    for part in str(v).replace("-", ".").split("."):
        out.append(int(part) if part.isdigit() else 0)
    return tuple(out)


def fetch_json(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "KaigeBaoxiao/%s" % VERSION,
                                               "Cache-Control": "no-cache",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    # GitHub Contents API 返回的是 {content: base64}，这里还原成清单本身
    if isinstance(data, dict) and data.get("encoding") == "base64" and data.get("content"):
        import base64

        data = json.loads(base64.b64decode(data["content"]).decode("utf-8", "replace"))
    return data


def swap_bat_text(new_exe: Path, target: Path) -> str:
    """等待旧进程退出 → 覆盖 exe → 重新启动 → 自删。"""
    return ("@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "ping -n 3 127.0.0.1 >nul\r\n"
            ":retry\r\n"
            'move /y "%s" "%s" >nul 2>&1\r\n'
            "if errorlevel 1 (\r\n"
            "  ping -n 2 127.0.0.1 >nul\r\n"
            "  goto retry\r\n"
            ")\r\n"
            'start "" "%s"\r\n'
            'del "%%~f0"\r\n' % (new_exe, target, target))


# ---------------------------------------------------------------- JS 桥
class Api:
    def __init__(self):
        self.window = None
        self.cfg = load_cfg()
        self._updating = False

    def bootstrap(self):
        global PAGE_READY
        PAGE_READY = True
        probe = "--selftest" in sys.argv
        _log("bootstrap probe=%s" % probe)
        probe_pdf = work_dir() / "selftest.pdf"
        if probe and not probe_pdf.exists():
            try:
                from PIL import Image

                Image.new("RGB", (595, 842), "white").save(str(probe_pdf), "PDF")
            except Exception as e:
                _log("probe pdf failed: %r" % (e,))
        return {"ok": True, "version": VERSION, "settings": self.cfg["settings"],
                "update_url": self.cfg.get("update_url", DEFAULT_UPDATE_URL),
                "cfg_path": str(CFG_PATH), "repo": REPO_URL,
                "frozen": bool(getattr(sys, "frozen", False)),
                "probe": probe,
                "probe_pdf": str(probe_pdf) if probe_pdf.exists() else ""}

    def report(self, data):
        """自检回传：页面把检测结果写盘，便于无人工验证打包产物。"""
        try:
            (work_dir() / "selftest.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:
            _log("report failed: %r" % (e,))
        if "--selftest" in sys.argv and self.window is not None:
            threading.Timer(0.4, lambda: self.window.destroy()).start()
        return {"ok": True}

    def save_settings(self, settings):
        if isinstance(settings, dict):
            self.cfg["settings"].update(settings)
            save_cfg(self.cfg)
        return {"ok": True}

    def set_update_url(self, url):
        self.cfg["update_url"] = (url or "").strip() or DEFAULT_UPDATE_URL
        save_cfg(self.cfg)
        return {"ok": True}

    # 选择与扫描
    def pick_folder(self, kind="image"):
        try:
            res = self.window.create_file_dialog(webview.FOLDER_DIALOG)
        except Exception as e:
            return {"ok": False, "error": str(e)}
        if not res:
            return {"ok": False, "cancel": True}
        paths = list(res) if isinstance(res, (list, tuple)) else [res]
        files = scan_pdfs(paths) if kind == "pdf" else scan_images(paths)
        return {"ok": True, "folder": Path(paths[0]).name, "files": files}

    def pick_files(self, kind="image"):
        try:
            if kind == "pdf":
                res = self.window.create_file_dialog(
                    webview.OPEN_DIALOG, allow_multiple=True,
                    file_types=("PDF 文件 (*.pdf)", "所有文件 (*.*)"))
            else:
                res = self.window.create_file_dialog(
                    webview.OPEN_DIALOG, allow_multiple=True,
                    file_types=("图片 (*.jpg;*.jpeg;*.png;*.gif;*.webp;*.bmp;*.svg)",
                                "所有文件 (*.*)"))
        except Exception as e:
            return {"ok": False, "error": str(e)}
        if not res:
            return {"ok": False, "cancel": True}
        paths = list(res)
        files = scan_pdfs(paths) if kind == "pdf" else scan_images(paths)
        return {"ok": True, "folder": "", "files": files}

    def render_pdf(self, path, dpi=PDF_DPI):
        try:
            return {"ok": True, "items": render_pdf(path, int(dpi))}
        except Exception as e:
            return {"ok": False, "error": str(e), "path": path}

    # 打印
    def print_job(self, payload):
        items = [i for i in ((payload or {}).get("items") or []) if i.get("url")]
        s = (payload or {}).get("settings") or self.cfg["settings"]
        if not items:
            return {"ok": False, "error": "没有可打印的内容"}
        try:
            start_server()
            html = build_print_html(items, s)
            key = uuid.uuid4().hex[:12]
            PRINT_CACHE[key] = html
            if len(PRINT_CACHE) > 12:
                for k in list(PRINT_CACHE.keys())[:-12]:
                    PRINT_CACHE.pop(k, None)
            url = "http://127.0.0.1:%d/print/%s" % (HTTP_PORT, key)
            os.startfile(url)  # type: ignore[attr-defined]
            return {"ok": True, "url": url}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # 升级
    def check_update(self, manual=True):
        url = (self.cfg.get("update_url") or DEFAULT_UPDATE_URL).strip()
        try:
            info = fetch_json(url)
        except Exception as e:
            return {"ok": False, "manual": manual, "error": "读取更新信息失败：%s" % e}
        latest = str(info.get("version", "")).strip()
        if not latest:
            return {"ok": False, "manual": manual, "error": "更新信息缺少 version 字段"}
        return {"ok": True, "manual": manual, "current": VERSION, "latest": latest,
                "has_update": vkey(latest) > vkey(VERSION), "notes": info.get("notes", ""),
                "url": info.get("url", ""), "sha256": info.get("sha256", ""),
                "size": info.get("size", 0), "page": info.get("page", "")}

    def apply_update(self, info):
        if self._updating:
            return {"ok": False, "error": "升级已在进行"}
        if not getattr(sys, "frozen", False):
            return {"ok": False, "error": "源码模式不支持自动升级，请使用打包后的 exe"}
        url = (info or {}).get("url") or ""
        if not url:
            page = (info or {}).get("page") or ""
            return {"ok": False, "error": "清单里没有下载地址",
                    "hint": ("请到发布页手动下载新版：%s" % page) if page else ""}
        self._updating = True
        try:
            new_exe = work_dir() / ("update_%d.exe" % int(time.time()))
            req = urllib.request.Request(url, headers={"User-Agent": "KaigeBaoxiao/%s" % VERSION})
            h = hashlib.sha256()
            with urllib.request.urlopen(req, timeout=120) as r, open(new_exe, "wb") as f:
                while True:
                    chunk = r.read(262144)
                    if not chunk:
                        break
                    h.update(chunk)
                    f.write(chunk)
            want = (info or {}).get("sha256") or ""
            if want and h.hexdigest().lower() != str(want).lower():
                try:
                    new_exe.unlink()
                except OSError:
                    pass
                return {"ok": False, "error": "安装包校验失败，请重新下载"}
            threading.Thread(target=self._swap_and_exit,
                             args=(new_exe, Path(sys.executable)), daemon=True).start()
            return {"ok": True, "restart": True}
        except Exception as e:
            self._updating = False
            return {"ok": False, "error": "下载失败：%s" % e}

    def _swap_and_exit(self, new_exe: Path, target: Path):
        bat = work_dir() / ("swap_%d.bat" % int(time.time()))
        bat.write_text(swap_bat_text(new_exe, target), encoding="utf-8")
        flags = 0x08000000 | 0x00000008
        try:
            subprocess.Popen(["cmd", "/c", str(bat)], creationflags=flags, close_fds=True)
        except Exception:
            self._updating = False
            return
        time.sleep(0.6)
        os._exit(0)

    def open_url(self, url):
        try:
            webbrowser.open(url or REPO_URL)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def open_cfg(self):
        try:
            os.startfile(str(CFG_PATH))  # type: ignore[attr-defined]
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------- 启动
def prepare_html():
    """ui.html 与 logo 落到临时目录，页面以 file:// 源加载。"""
    src = res_dir() / "ui.html"
    dst_dir = work_dir()
    dst = dst_dir / "ui.html"
    try:
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        logo = res_dir() / "assets" / "logo128.png"
        if logo.exists():
            (dst_dir / "logo128.png").write_bytes(logo.read_bytes())
    except Exception:
        dst = src
    return dst


def _selftest(window):
    try:
        time.sleep(3.0)
        out = {
            "bridge": window.evaluate_js("!!(window.pywebview && window.pywebview.api)"),
            "version": window.evaluate_js("document.getElementById('ver').textContent"),
            "logo": window.evaluate_js(
                "(function(){var i=document.querySelector('header img.logo');"
                "return i? i.naturalWidth : -1})()"),
            "paperOptions": window.evaluate_js(
                "document.getElementById('paper').options.length"),
            "colsMax": window.evaluate_js(
                "document.getElementById('cols').max"),
            "frozen": bool(getattr(sys, "frozen", False)),
            "http_port": HTTP_PORT,
        }
        try:
            tp = work_dir() / "selftest.pdf"
            if not tp.exists():
                from PIL import Image

                Image.new("RGB", (595, 842), "white").save(str(tp), "PDF")
            out["pdf_pages"] = len(render_pdf(str(tp), 72))
        except Exception as e:
            out["pdf_error"] = repr(e)
        (work_dir() / "selftest.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:
        try:
            (work_dir() / "selftest.error.txt").write_text(str(e), encoding="utf-8")
        except Exception:
            pass
    finally:
        try:
            window.destroy()
        except Exception:
            pass


def main():
    _log("start v%s frozen=%s" % (VERSION, bool(getattr(sys, "frozen", False))))
    start_server()
    clean_pdf_cache()
    api = Api()
    ui = prepare_html()
    _log("html ready: %s" % ui)
    window = webview.create_window(
        APP_NAME, url=str(ui), js_api=api,
        width=1380, height=920, min_size=(1080, 680),
        background_color="#eceff3", text_select=False)
    api.window = window
    # 图标已嵌入 exe（PyInstaller --icon），不再传给 webview，
    # 否则 winforms 后端会抛 RPC_E_CANTCALLOUT_ININPUTSYNCCALL
    kwargs = {"gui": "edgechromium", "private_mode": True}

    # WebView2 偶发首帧不加载：起守护线程，页面未按时就绪就重新载入
    def _watchdog():
        for attempt in range(1, 4):
            time.sleep(9 if attempt == 1 else 7)
            if PAGE_READY:
                _log("page ready (attempt %d)" % attempt)
                return
            _log("page not ready, reload #%d" % attempt)
            try:
                window.load_url(str(ui))
            except Exception as e:
                _log("reload failed: %r" % (e,))

    threading.Thread(target=_watchdog, daemon=True).start()
    # 自检不走 evaluate_js（该接口在部分环境下会卡住），
    # 改为页面加载后通过 api.report 回传结果
    probe = None
    try:
        _log("webview.start icon=%s" % kwargs.get("icon"))
        webview.start(probe, window, **kwargs)
        _log("webview.start returned")
    except Exception as e:
        _log("start failed: %r" % (e,))
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0, "启动失败：%s\n\n请确认已安装 Microsoft Edge WebView2 运行时。" % e,
                APP_NAME, 0x10)
        except Exception:
            pass


if __name__ == "__main__":
    main()
