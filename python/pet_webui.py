# -*- coding: utf-8 -*-
"""Kirara 网页面板：用 WebView2（pywebview）承载「服装」与「提示词」两个子窗口。

由 pet_window.py 以子进程方式拉起，避免和桌宠的 win32 消息循环抢主线程。
所有数据通过 --spec 传入；窗口动作经 127.0.0.1 控制端口回传桌宠进程。

用法（内部）：
    python pet_webui.py --spec <json 路径>
"""

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import webview


class PanelApi(object):
    def __init__(self, spec):
        self._spec = spec
        self._window = None
        self._ready = threading.Event()

    # ---- 通用 ----

    def _auth_headers(self):
        """发行版会话令牌：无 token 时返回普通头（宿主未启用保护则不需要）。"""
        token = (self._spec.get("token") or "").strip()
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Kirara-Token"] = token
        return headers

    def bootstrap(self):
        self._ready.set()
        return {
            "panel": self._spec.get("panel"),
            "title": self._spec.get("title") or "Kirara",
            "session_id": self._spec.get("session_id") or "",
        }

    def close(self):
        # pywebview 6 + pythonnet 在 destroy() 时会在 WinForms 属性上无限递归，
        # 这里直接结束面板子进程；窗口随进程退出，桌宠侧按进程存活状态清理。
        _exit_panel()
        return True

    # ---- 提示词（Kirara 会话面板） ----

    def history(self):
        self._ready.set()
        data = self._read_session()
        messages = data.get("messages") or []
        if len(messages) > 60:
            messages = messages[-60:]
        return {"messages": messages, "system": data.get("system") or ""}

    def send(self, text):
        text = str(text or "").strip()
        if not text:
            return {"ok": False, "error": "内容为空"}
        base = (self._spec.get("server_base") or "").rstrip("/")
        if not base:
            return {"ok": False, "error": "未找到 SimChat 服务地址"}
        try:
            if self._spec.get("ensure_session", True):
                self._ensure_session(base)
        except RuntimeError as error:
            return {"ok": False, "error": str(error)}
        data = self._read_session()
        payload = json.dumps({
            "message": text,
            "session_id": self._spec.get("session_id"),
            "system": data.get("system") or None,
        }).encode("utf-8")
        request = urllib.request.Request(
            base + "/api/chat", data=payload, method="POST",
            headers=self._auth_headers(),
        )
        final = ""
        error_text = ""
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                for raw in response:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    kind = event.get("event")
                    if kind == "token":
                        final += event.get("content") or ""
                        self._push({"event": "token", "content": event.get("content") or ""})
                    elif kind == "final":
                        final = event.get("content") or final
                    elif kind == "error":
                        error_text = event.get("message") or "生成失败"
                    elif kind == "aborted":
                        final = event.get("content") or final
                        error_text = error_text or "已中止"
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            error_text = _http_message(body) or ("请求失败: HTTP %s" % error.code)
        except urllib.error.URLError as error:
            error_text = "无法连接 SimChat 服务：%s" % (error.reason,)
        if error_text:
            return {"ok": False, "error": error_text, "text": final}
        return {"ok": True, "text": final}

    def _ensure_session(self, base):
        mod_id = self._spec.get("mod_id") or "kirara"
        request = urllib.request.Request(
            base + "/api/mods/chat-cards/%s/ensure" % mod_id,
            data=b"{}", method="POST",
            headers=self._auth_headers(),
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                response.read()
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            raise RuntimeError(_http_message(body) or ("会话创建失败: HTTP %s" % error.code))
        except urllib.error.URLError as error:
            raise RuntimeError("无法连接 SimChat 服务：%s" % (error.reason,))

    def _read_session(self):
        path = os.path.join(
            self._spec.get("sessions_dir") or "",
            str(self._spec.get("session_id") or "") + ".json",
        )
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle) or {}
        except (OSError, ValueError):
            return {}

    def _push(self, event):
        window = self._window
        if window is None:
            return
        try:
            window.evaluate_js("window.kiraraStream && window.kiraraStream(%s)"
                               % json.dumps(event, ensure_ascii=False))
        except Exception:
            pass


def _http_message(body):
    try:
        data = json.loads(body)
    except ValueError:
        return ""
    if isinstance(data, dict):
        return str(data.get("error") or data.get("message") or "")
    return ""


def _exit_panel():
    """退出面板子进程（不要调用 webview.destroy）。"""
    try:
        sys.stderr.flush()
        sys.stdout.flush()
    except Exception:
        pass
    os._exit(0)


def _round_window(title):
    """Win11 圆角：让窗口本身也是圆的，避免圆角外露出矩形窗底。"""
    def run():
        time.sleep(1.2)
        try:
            import ctypes

            hwnd = ctypes.windll.user32.FindWindowW(None, title)
            if not hwnd:
                return
            preference = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 33, ctypes.byref(preference), ctypes.sizeof(preference))
        except Exception:
            pass

    threading.Thread(target=run, name="webui-round", daemon=True).start()


def _start_smoke(api, window, panel, seconds):
    """开发自检：确认页面加载并调用了桥接，然后退出子进程。"""
    def run():
        deadline = time.time() + max(2.0, seconds)
        while time.time() < deadline and not api._ready.is_set():
            time.sleep(0.1)
        print("[webui][smoke] %s bootstrap_called=%s" % (panel, api._ready.is_set()),
              file=sys.stderr, flush=True)
        time.sleep(0.5)
        _exit_panel()

    threading.Thread(target=run, name="webui-smoke", daemon=True).start()


def _wait_show_flag(window, flag_path):
    """轮询 show flag：桌宠侧 touch 一次即唤起/置前窗口（预启动隐藏模式的唤醒协议）。

    启动时记录的初始 mtime 不触发显示（避免旧残留文件误触发）；
    之后每次 mtime 变化都调用 show()——pywebview 的 show 幂等，已显示则为置前。
    """
    last_mtime = None
    while True:
        try:
            mtime = os.path.getmtime(flag_path)
        except OSError:
            time.sleep(0.2)
            continue
        if last_mtime is not None and mtime != last_mtime:
            try:
                window.show()
            except Exception:
                return
        if last_mtime is None:
            last_mtime = mtime
        else:
            last_mtime = mtime
        time.sleep(0.2)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pet_webui")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--hidden", action="store_true",
                        help="隐藏启动（桌宠预启动待命），由 show flag 唤起")
    parser.add_argument("--smoke", type=float, default=0.0,
                        help="自检：打开后探一次桥接再自动关闭")
    args = parser.parse_args(argv)
    with open(args.spec, "r", encoding="utf-8") as handle:
        spec = json.load(handle)
    panel = spec.get("panel") or "chat"
    show_flag = spec.get("show_flag") or ""
    if show_flag and os.path.isfile(show_flag):
        try:
            os.remove(show_flag)
        except OSError:
            pass
    api = PanelApi(spec)
    title = "Kirara · " + (spec.get("title") or "提示词")
    window = webview.create_window(
        title,
        url="file:///" + (spec.get("html") or "").replace("\\", "/"),
        js_api=api,
        width=int(spec.get("width") or 420),
        height=int(spec.get("height") or 560),
        x=spec.get("x"),
        y=spec.get("y"),
        frameless=True,
        on_top=True,
        resizable=False,
        hidden=args.hidden,
        background_color="#ff69b4",
    )
    api._window = window
    if show_flag and args.hidden:
        threading.Thread(
            target=_wait_show_flag, args=(window, show_flag),
            name="kirara-webui-show", daemon=True,
        ).start()
    if (os.environ.get("KIRARA_WEBUI_ROUND") or "1") != "0":
        _round_window(title)
    print("[webui] %s 面板启动" % panel, file=sys.stderr)
    if args.smoke > 0:
        _start_smoke(api, window, panel, args.smoke)
    webview.start(gui="edgechromium")
    print("[webui] %s 面板已关闭" % panel, file=sys.stderr)


if __name__ == "__main__":
    main()
