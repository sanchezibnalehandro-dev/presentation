"""Experimental LAN presenter. Standard library only; no repository-wide static server."""
import argparse
import hmac
import ipaddress
import json
import mimetypes
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
STUDIO = HERE.parent
PRIVATE = STUDIO / "private-decks"
TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

def load_deck(path, studio=STUDIO):
    root = (studio / "private-decks").resolve()
    path = Path(path).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".json":
        raise ValueError("JSON должен находиться в course-studio/private-decks")
    if path.stat().st_size > 1_000_000:
        raise ValueError("JSON больше 1 МБ")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data.get("lessons"), list):
        raise ValueError("Нет lessons")
    frames = []
    for lesson in data["lessons"]:
        for cue in lesson["cues"]:
            v = cue["visual"]
            if (v.get("mode") or v.get("kind")) != "image":
                raise ValueError("MVP поддерживает только image-кадры")
            src = v.get("src")
            if not isinstance(src, str) or not src or any(x in src for x in ("\\", ":", "%", "?","#")) or src.startswith("/") or ".." in src.split("/"):
                raise ValueError("Недопустимый путь изображения")
            img = (studio / src).resolve()
            if not img.is_relative_to(path.parent) or not img.is_relative_to(root) or img.suffix.lower() not in TYPES or not img.is_file():
                raise ValueError("Изображение отсутствует или вне папки выбранного набора: " + src)
            speech = cue.get("speech")
            if not isinstance(speech,list) or not all(isinstance(x,str) for x in speech):
                raise ValueError("Нужен speech[]")
            title, action, at = cue.get("title",""), cue.get("action",""), cue.get("at","")
            if not all(isinstance(x,str) for x in (title,action,at)):
                raise ValueError("Некорректные заметки")
            frames.append(dict(path=img,title=title,speech=speech,action=action,at=at))
    if not 1 <= len(frames) <= 100:
        raise ValueError("Нужно от 1 до 100 image-кадров")
    return frames

class State:
    def __init__(self, frames, lan_url):
        self.frames = frames
        self.lan_url = lan_url
        self.pair = secrets.token_urlsafe(32)
        self.cookie = secrets.token_urlsafe(32)
        self.index = 0
        self.rev = 0
        self.blackout = False
        self.started = None
        self.cv = threading.Condition()
    def snapshot(self, host=False):
        f = self.frames[self.index]
        result = dict(index=self.index,total=len(self.frames),rev=self.rev,
                      image="/media/"+str(self.index),blackout=self.blackout)
        if host:
            result.update(title=f["title"],speech=f["speech"],action=f["action"],at=f["at"],
                          elapsed=0 if self.started is None else int(time.monotonic()-self.started),
                          running=self.started is not None)
        return result
    def command(self, value):
        with self.cv:
            if type(value.get("rev")) is not int or value["rev"] != self.rev:
                return False
            op = value.get("op")
            if op == "jump":
                n = value.get("index")
                if type(n) is not int or not 0 <= n < len(self.frames):
                    return False
                self.index = n
            elif op == "blackout":
                self.blackout = not self.blackout
            elif op == "start":
                if self.started is None:
                    self.started = time.monotonic()
            else:
                return False
            self.rev += 1
            self.cv.notify_all()
            return True

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *_): pass
    @property
    def state(self): return self.server.state
    @property
    def local(self): return self.server.local
    def valid_host(self):
        return self.headers.get("Host") == self.server.authority
    def authorized(self):
        try:
            c=SimpleCookie(self.headers.get("Cookie",""))
            return "presenter" in c and hmac.compare_digest(c["presenter"].value,self.state.cookie)
        except Exception: return False
    def send_bytes(self, status, body, content_type, cookie=False):
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if cookie:
            self.send_header("Set-Cookie","presenter="+self.state.cookie+"; Path=/; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(body)
    def reply(self, status, value, cookie=False):
        self.send_bytes(status,json.dumps(value,ensure_ascii=False).encode(),"application/json; charset=utf-8",cookie)
    def forbidden(self): self.reply(403,{"error":"Forbidden"})
    def do_GET(self):
        if not self.valid_host(): return self.forbidden()
        p=urlsplit(self.path).path
        if p in ("/","/host"):
            return self.send_bytes(200,(HERE/"host.html").read_bytes(),"text/html; charset=utf-8")
        if p=="/screen" and self.local:
            return self.send_bytes(200,(HERE/"screen.html").read_bytes(),"text/html; charset=utf-8")
        if p in ("/app.js","/style.css","/qrcode.js"):
            f=(STUDIO.parent/"vendor"/"qrcode.min.js") if p=="/qrcode.js" else HERE/p[1:]
            return self.send_bytes(200,f.read_bytes(),"text/css; charset=utf-8" if p.endswith(".css") else "application/javascript; charset=utf-8")
        if p=="/api/pair-url" and self.local and self.authorized():
            return self.reply(200,{"url":self.state.lan_url+"/host#"+self.state.pair})
        if p in ("/api/state","/api/events"):
            if not self.authorized(): return self.forbidden()
            if p.endswith("events"): return self.events(True)
            with self.state.cv: return self.reply(200,self.state.snapshot(True))
        if p in ("/api/screen-state","/api/screen-events") and self.local:
            if p.endswith("events"): return self.events(False)
            with self.state.cv: return self.reply(200,self.state.snapshot(False))
        if p.startswith("/media/") and (self.local or self.authorized()):
            n=p.removeprefix("/media/")
            if n.isascii() and n.isdecimal() and len(n)<=3 and int(n)<len(self.state.frames):
                f=self.state.frames[int(n)]["path"]
                return self.send_bytes(200,f.read_bytes(),TYPES[f.suffix.lower()])
        self.reply(404,{"error":"Not found"})
    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin")!="http://"+self.server.authority or self.headers.get_content_type()!="application/json":
            self.close_connection=True
            return self.forbidden()
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=4096: raise ValueError()
            v=json.loads(self.rfile.read(n))
            if not isinstance(v,dict): raise ValueError()
        except (ValueError,UnicodeError): return self.reply(400,{"error":"Bad request"})
        if self.path=="/api/pair":
            token=v.get("token")
            if isinstance(token,str) and hmac.compare_digest(token,self.state.pair):
                return self.reply(200,{"ok":True},True)
            return self.forbidden()
        if self.path=="/api/command" and self.authorized():
            ok=self.state.command(v)
            with self.state.cv: return self.reply(200 if ok else 409,self.state.snapshot(True))
        return self.forbidden()
    def events(self, host):
        self.send_response(200)
        self.send_header("Content-Type","text/event-stream; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Connection","close")
        self.end_headers()
        self.close_connection=True
        self.connection.settimeout(10)
        last=-1
        try:
            while True:
                with self.state.cv:
                    if self.state.rev==last: self.state.cv.wait(5)
                    current=self.state.snapshot(host)
                if current["rev"]!=last:
                    data=("data: "+json.dumps(current,ensure_ascii=False)+"\n\n").encode()
                    last=current["rev"]
                else: data=b"event: heartbeat\ndata: {}\n\n"
                self.wfile.write(data)
                self.wfile.flush()
        except (OSError,ValueError): return

def candidates():
    found=set()
    for item in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET):
        a=item[4][0]
        ip=ipaddress.ip_address(a)
        if is_lan(ip): found.add(a)
    return sorted(found)
def is_lan(ip):
    return isinstance(ip,ipaddress.IPv4Address) and any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))

# Query actual Windows hardware adapters, not the hostname's unordered list
# (which can contain WSL, Hyper-V and VPN addresses).
WINDOWS_ADAPTERS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$items = @(Get-NetAdapter -Physical | Where-Object {$_.Status -eq 'Up'} | ForEach-Object {
    $a = $_
    $gw = @(Get-NetRoute -InterfaceIndex $a.ifIndex -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue)
    Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
      Where-Object {$_.AddressState -eq 'Preferred' -and -not $_.SkipAsSource} |
      ForEach-Object {
        [PSCustomObject]@{
          address = $_.IPAddress
          name = $a.Name
          description = $a.InterfaceDescription
          medium = [string]$a.NdisPhysicalMedium
          gateway = ($gw.Count -gt 0)
          index = $a.ifIndex
        }
      }
})
ConvertTo-Json -InputObject $items -Compress -Depth 3
"""

def rank_adapters(records):
    """Rank private addresses of active physical adapters, preferring Wi-Fi.
    Refuse to guess if multiple different addresses have identical top rank."""
    ranked = []
    for r in records:
        if not isinstance(r, dict):
            continue
        try:
            ip = ipaddress.ip_address(r.get("address", ""))
        except ValueError:
            continue
        if not is_lan(ip):
            continue
        name = str(r.get("name", ""))
        desc = str(r.get("description", ""))
        label = (name + " " + desc).lower()
        if any(x in label for x in ("vpn", "wireguard", "wintun", "tailscale", "zerotier", "hyper-v", "virtual", "vmware", "virtualbox", "loopback", "bluetooth", "wsl")):
            continue
        medium = str(r.get("medium", "")).lower()
        wifi = medium in ("1", "9", "wirelesslan", "native802_11") or any(x in medium+label for x in ("wi-fi", "wifi", "wireless", "wlan", "802.11", "беспровод"))
        rank = (int(wifi), int(r.get("gateway") is True))
        ranked.append((rank, str(ip), name))
    ranked.sort(key=lambda x: (x[0], x[1]), reverse=True)
    if not ranked:
        return None
    top = [r for r in ranked if r[0] == ranked[0][0]]
    if len({r[1] for r in top}) != 1:
        return None
    return top[0][1], top[0][2]

def auto_adapter():
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_ADAPTERS],
            capture_output=True, check=True, timeout=12,
            encoding="utf-8-sig", errors="strict")
        records = json.loads(out.stdout)
        if isinstance(records, dict):
            records = [records]
        return rank_adapters(records) if isinstance(records, list) else None
    except (OSError, subprocess.SubprocessError, ValueError, UnicodeError):
        return None

def choose_file():
    from tkinter import Tk, filedialog
    root=Tk(); root.withdraw()
    path=filedialog.askopenfilename(title="Выберите сценарий Course Studio",initialdir=str(PRIVATE),filetypes=[("JSON","*.json")])
    root.destroy()
    if not path: raise SystemExit("Файл не выбран")
    return path
def make_server(address, port, state, local):
    s=ThreadingHTTPServer((address,port),Handler)
    s.state=state;s.local=local;s.authority=address+":"+str(s.server_address[1])
    return s
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--deck")
    parser.add_argument("--host",help="LAN IPv4 адрес физического адаптера (переопределяет авто)")
    parser.add_argument("--manual",action="store_true",help="Ручной выбор IPv4 вместо автоопределения")
    parser.add_argument("--port",type=int,default=8765)
    args=parser.parse_args()
    frames=load_deck(args.deck or choose_file())
    ip=args.host
    if not ip and not args.manual:
        selected=auto_adapter()
        if selected:
            ip,name=selected
            print("Автоматически выбран адаптер:",name,"—",ip)
    if not ip:
        print("Автоматический выбор недоступен или неоднозначен. Укажите адрес вручную.")
        try: print("Найденные частные IPv4:",", ".join(candidates()) or "нет")
        except OSError: pass
        ip=input("Введите IPv4 Wi-Fi/Ethernet ноутбука (не VPN): ").strip()
    if not is_lan(ipaddress.ip_address(ip)): raise ValueError("Нужен частный LAN IPv4")
    if not 1024<=args.port<=65535: raise ValueError("Недопустимый порт")
    state=State(frames,"http://"+ip+":"+str(args.port))
    local=make_server("127.0.0.1",args.port,state,True)
    try: lan=make_server(ip,args.port,state,False)
    except Exception:
        local.server_close();raise
    threading.Thread(target=local.serve_forever,daemon=True).start()
    print("Пульт ноутбука открыт. QR планшета находится в пульте.")
    print("LAN:",state.lan_url,"; для остановки Ctrl+C. Только доверенная частная сеть.")
    webbrowser.open("http://"+local.authority+"/host#"+state.pair)
    try: lan.serve_forever()
    except KeyboardInterrupt: pass
    finally: local.shutdown(); local.server_close(); lan.server_close()
if __name__=="__main__": main()
