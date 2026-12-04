"""設定ファイル (config.yaml) の読み書き・プロファイル・スライダー音量の計算"""

import os
import re
import sys

import yaml

import leds

IS_MAC = sys.platform == "darwin"

NOISE_THRESHOLDS = {"none": 0.005, "low": 0.015, "default": 0.025, "high": 0.035}   # none は 1% ごと (位置は 1% 刻みなので 0.01 だと誤差で止まる)
SPECIAL_TARGETS = {"master", "mic", "system", "deej.current", "deej.unmapped", "deej.game"}
TAB_RE = re.compile(r"^tab\.([1-9]\d*)$")
# アプリの名前: Windows は exe 名、Mac は .app の名前 (どちらも小文字)
EXE_RE = re.compile(r"^[\w .\-()+&']+\.(exe|app)$")
OBS_RE = re.compile(r"^obs:([^\x00-\x1f|]{1,100})$")
PROFILE_NAME_RE = re.compile(r"^[^\x00-\x1f]{1,24}$")
DEFAULT_PROFILE = "標準"
LED_MODES = ("off", "status", "meter")
LANGUAGES = ("auto", "ja", "en")

# スライダーごとの音量の上限 (%) と「100% にする位置」(スライダーの何 % の所か)
MAX_VOLUME_RANGE = (10, 400)
UNITY_RANGE = (5, 95)
GLIDE_RANGE = (0.0, 10.0)    # 秒。音量がスライダーについてくるまでの時間 (0 = すぐ)
UNITY_SNAP = 0.02            # 100% の位置の前後これだけは 100% ちょうどに吸い付かせる

DEFAULT_CONFIG = """slider_mapping:
  0: tab.1
  1: tab.2
  2: tab.3
  3: discord.exe
  4: deej.current
  5: master
enabled: true
invert_sliders: false
com_port: COM3
baud_rate: 9600
noise_reduction: default
websocket_port: 8765
"""
if IS_MAC:
    # Mac のポート名は差した口ごとに変わるので仮の名前にしておく (見つからなければ USB のポートを探す)
    DEFAULT_CONFIG = (DEFAULT_CONFIG.replace("discord.exe", "discord.app")
                      .replace("com_port: COM3", "com_port: /dev/cu.usbserial"))

CONFIG_HEADER = """\
# deej-tab の設定
# 設定画面 (タスクトレイのアイコン) から変更すると、このファイルが書き換わります。
# 手で書き換えても、保存すると自動で読み直します。
#
# slider_mapping の割り当て先:
#   master / mic / system / deej.current / deej.unmapped / xxx.exe / tab.1, tab.2 …
# enabled: false にすると、スライダーを動かしても音量を変えません (一時停止)
# invert_sliders: 全スライダーの向きの反転。slider_options の invert があるスライダーはそちらが優先
#   (足し合わせないので、両方オンでも元に戻ることはありません)
# slider_options: スライダーごとの設定 (書いていない項目は既定値)
#   invert: true / false          向きの反転
#   max_volume: 150               いちばん上まで上げた時の音量 (%)。100 を超える分は Chrome タブ・OBS だけに効く
#   unity_position: 50            スライダーのどこで 100% になるか (%)。書かなければ比例 (150% なら 67%)
#   glide: 1.0                    音量がスライダーについてくるまでの時間 (秒)。書かなければ下の glide
# device_id: つないだコントローラーの ID (ファームウェアが送る)。com_port が見つからない時、
#   USB のポートを順に開いて同じ ID のコントローラーを探し、com_port を書き換える (別の USB の口に差した時)
# slider_calibration: スライダーの端の位置 (設定画面の「端の位置を合わせる」で測る)。
#   0: [12, 1008]  生の値 12 以下を 0%、1008 以上を 100% にする。書いていないスライダーは 0〜1023。
#   プロファイルを切り替えても変わらない。Nano にも送り、LED も同じ範囲で動く
# glide: 0.3  音量がスライダーについてくるまでの時間 (秒、全スライダー)。0 ならすぐ (目標の 95% まで近づく時間)
# restore_on_pause: 一時停止・終了した時に、Windows (全体の音量以外) と OBS の音量を deej-tab が変える前に戻す
# pickup: プロファイルを切り替えた時、スライダーが今の音量の位置を通るまで効かせない (音量が飛ばない)
# update_check: 起動した時と 1 日 1 回、GitHub に新しい版があるか問い合わせる (false で問い合わせない)
# hotkeys.pause: 一時停止のショートカット (例: ctrl+alt+p)
# language: 画面の言語 auto (Windows の表示言語に合わせる) / ja / en
# led_mode: off / status (状態を表示) / meter (音に合わせて光る)。ファームウェア deej-6ch-led が必要
# led_params: LED の光り方の数値 (設定画面の「LED の光り方」で変える。既定から変えたものだけ書く)
# led_presets: 光り方ごとに覚えた明るさなど (切り替えると、その光り方で前に使っていた数値に戻す)
# obs: OBS 連携 (obs-websocket)。割り当て先は obs:ソース名
# profiles: 割り当て一式 (slider_mapping・slider_options) を名前を付けて保存したもの。
#   active_profile が今のプロファイル (上の slider_mapping がその中身)。
#   auto_apps: そのアプリが前に来たら自動で切り替える / hotkey: 切り替えのショートカット

"""


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def slider_position(v, max_volume=1.0, unity=None):
    """slider_volume の逆: 音量 v になるスライダーの位置 (ピックアップの目印用)"""
    if max_volume <= 1.0:
        return clamp(v / max_volume, 0.0, 1.0)
    u = unity if unity is not None else 1.0 / max_volume
    if v <= 1.0:
        return clamp(v * u, 0.0, 1.0)
    return clamp(u + (v - 1.0) / (max_volume - 1.0) * (1.0 - u), 0.0, 1.0)


def mul_to_volume(mul):
    """OBS・タブのゲイン → スライダーの音量 (volume_to_mul の逆)"""
    return mul ** 0.5 if mul <= 1 else mul


def slider_volume(p, max_volume=1.0, unity=None):
    """スライダーの位置 p (0〜1) → 音量 (0〜max_volume。1.0 = 100%)。

    max_volume が 1 以下なら比例。1 を超える時は unity (位置) で 100% になるように2本の直線でつなぐ:
    下半分は 0〜100%、上半分は 100%〜max_volume。unity が None なら比例と同じ位置 (1 / max_volume)。
    100% の前後 UNITY_SNAP は 100% ちょうどにする (ちょうど 100% に合わせやすいように)"""
    if max_volume <= 1.0:
        return round(p * max_volume, 2)
    u = unity if unity is not None else 1.0 / max_volume
    if abs(p - u) <= UNITY_SNAP:
        return 1.0
    if p < u:
        return round(p / u, 2)
    return round(1.0 + (p - u) / (1.0 - u) * (max_volume - 1.0), 2)


class Config:
    def __init__(self, path):
        self.path = path
        self.mtime = None
        self.mapping = {}          # {slider_idx: [target, ...]} (小文字)
        self.enabled = True
        self.invert = False        # 全体の反転 (スライダーごとの指定がないスライダーに使う)
        self.sliders = {}          # {slider_idx: {"invert": bool, "max_volume": %, "unity_position": %}} (書いてある項目だけ)
        self.com_port = "COM4"
        self.baud_rate = 9600
        self.noise = "default"
        self.ws_port = 8765
        self.restore_on_pause = True
        self.pickup = True
        self.update_check = True   # 新しい版を自動で確かめる
        self.glide_default = 0.0
        self.calibration = {}      # {slider_idx: (下端, 上端)} 生の値 (合わせたスライダーだけ)
        self.device_id = ""        # 最後につないだコントローラーの ID (8 桁の 16 進。分からなければ "")
        self.hotkeys = {"pause": ""}
        self.led_mode = "status"
        self.language = "auto"     # 画面の言語 (auto / ja / en)
        self.led_params = {}       # 光り方の数値のうち、既定から変えたもの (leds.PARAMS の名前)
        self.led_presets = {}      # 光り方ごとに覚えた数値 {"IDLE_STYLE": {"5": {"DIM": 20, …}}}
        self.obs = {"enabled": False, "host": "127.0.0.1", "port": 4455, "password": ""}
        self.active_profile = DEFAULT_PROFILE
        self.profiles = {}         # {名前: {"auto_apps": [...], "hotkey": "..."}} (割り当ての中身はファイルにだけ持つ)
        self._tab_slots = []
        self._mapped_names = frozenset()

    def load(self):
        raw = self._read()
        mapping = {}
        for k, v in (raw.get("slider_mapping") or {}).items():
            targets = v if isinstance(v, list) else [v]
            mapping[int(k)] = [str(t).strip().lower() for t in targets if t is not None]
        self.mapping = mapping
        self.enabled = bool(raw.get("enabled", True))
        self.invert = bool(raw.get("invert_sliders", False))
        self.sliders = parse_slider_options(raw.get("slider_options"))
        self.com_port = str(raw.get("com_port", "COM4"))
        self.baud_rate = int(raw.get("baud_rate", 9600))
        noise = str(raw.get("noise_reduction", "default")).lower()
        self.noise = noise if noise in NOISE_THRESHOLDS else "default"
        self.ws_port = int(raw.get("websocket_port", 8765))
        self.restore_on_pause = bool(raw.get("restore_on_pause", True))
        self.pickup = bool(raw.get("pickup", True))
        self.update_check = bool(raw.get("update_check", True))
        lang = str(raw.get("language", "auto")).lower()
        self.language = lang if lang in LANGUAGES else "auto"
        self.glide_default = parse_glide(raw.get("glide", 0.0))
        dev = str(raw.get("device_id") or "").upper()
        self.device_id = dev if re.fullmatch(r"[0-9A-F]{8}", dev) else ""
        cal = raw.get("slider_calibration")
        self.calibration = leds.normalize_calibration(cal if isinstance(cal, dict) else {})
        hk = raw.get("hotkeys") if isinstance(raw.get("hotkeys"), dict) else {}
        self.hotkeys = {"pause": str(hk.get("pause") or "")}
        led = str(raw.get("led_mode", "status")).lower()
        self.led_mode = led if led in LED_MODES else "status"
        lp = raw.get("led_params")
        self.led_params = leds.normalize_params(lp if isinstance(lp, dict) else {})
        pr = raw.get("led_presets")
        self.led_presets = leds.normalize_presets(pr if isinstance(pr, dict) else {})
        obs = raw.get("obs") if isinstance(raw.get("obs"), dict) else {}
        self.obs = {"enabled": bool(obs.get("enabled", False)), "host": str(obs.get("host") or "127.0.0.1"),
                    "port": int(obs.get("port") or 4455), "password": str(obs.get("password") or "")}
        self.active_profile = str(raw.get("active_profile") or DEFAULT_PROFILE)
        profiles = {}
        for name, p in (raw.get("profiles") or {}).items():
            if not isinstance(p, dict):
                continue
            profiles[str(name)] = {
                "auto_apps": [str(a).lower() for a in (p.get("auto_apps") or []) if EXE_RE.match(str(a).lower())],
                "hotkey": str(p.get("hotkey") or ""),
            }
        profiles.setdefault(self.active_profile, {"auto_apps": [], "hotkey": ""})
        self.profiles = profiles
        self.mtime = os.path.getmtime(self.path)
        # スライダーを動かすたびに使うので、読み込んだ時に作っておく
        slots, names = set(), set()
        for targets in mapping.values():
            for t in targets:
                m = TAB_RE.match(t)
                if m:
                    slots.add(int(m.group(1)))
                elif t not in SPECIAL_TARGETS and not OBS_RE.match(t):
                    names.add(t)
        self._tab_slots = sorted(slots)
        self._mapped_names = frozenset(names)

    def _read(self):
        with open(self.path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def _write(self, raw):
        """書き込んで読み直す。今のプロファイルの中身 (slider_mapping・slider_options) は profiles にも写す。
        プロファイルを 1 つしか使っていなければ profiles は書かない (deej と同じ形のまま)"""
        profiles, active = self._profiles_raw(raw)
        extra = any(p.get("auto_apps") or p.get("hotkey") for p in profiles.values())
        if len(profiles) > 1 or extra or active != DEFAULT_PROFILE:
            raw["profiles"] = profiles
            raw["active_profile"] = active
        else:
            raw.pop("profiles", None)
            raw.pop("active_profile", None)
        body = yaml.safe_dump(raw, allow_unicode=True, sort_keys=False, default_flow_style=False)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(CONFIG_HEADER + body)
        os.replace(tmp, self.path)
        self.load()

    def save(self, mapping=None, sliders=None, **options):
        """config.yaml を書き換えて読み直す。知らないキーはそのまま残す (コメントは消える)"""
        raw = self._read()
        if mapping is not None:
            raw["slider_mapping"] = {
                int(k): (v[0] if len(v) == 1 else list(v))
                for k, v in sorted(mapping.items()) if v
            }
        raw.update(options)
        if "slider_calibration" in options:
            cal = leds.normalize_calibration(options["slider_calibration"])
            raw["slider_calibration"] = {i: list(v) for i, v in sorted(cal.items())}
        for key in ("led_params", "led_presets", "slider_calibration"):
            if key in options and not options[key]:
                raw.pop(key, None)   # 全部既定・何も覚えていなければ書かない
        if sliders is not None:
            opts = {int(k): dict(v) for k, v in sorted(sliders.items()) if v}
            if opts:
                raw["slider_options"] = opts
            else:
                raw.pop("slider_options", None)
        self._write(raw)

    # ---------- プロファイル ----------

    @staticmethod
    def _profiles_raw(raw):
        """ファイルの profiles に、今のプロファイルの中身 (上の slider_mapping など) を写したもの"""
        profiles = {str(k): dict(v) for k, v in (raw.get("profiles") or {}).items() if isinstance(v, dict)}
        active = str(raw.get("active_profile") or DEFAULT_PROFILE)
        cur = profiles.setdefault(active, {})
        cur["slider_mapping"] = raw.get("slider_mapping") or {}
        if raw.get("slider_options"):
            cur["slider_options"] = raw["slider_options"]
        else:
            cur.pop("slider_options", None)
        return profiles, active

    def switch_profile(self, name):
        """切り替えたら True (もうそのプロファイルなら False)"""
        raw = self._read()
        profiles, active = self._profiles_raw(raw)
        if name not in profiles:
            raise ValueError(f"プロファイルがありません: {name}")
        if name == active:
            return False
        p = profiles[name]
        raw["slider_mapping"] = p.get("slider_mapping") or {}
        if p.get("slider_options"):
            raw["slider_options"] = p["slider_options"]
        else:
            raw.pop("slider_options", None)
        raw["profiles"] = profiles
        raw["active_profile"] = name
        self._write(raw)
        return True

    @staticmethod
    def _check_name(name):
        if not isinstance(name, str) or not PROFILE_NAME_RE.match(name) or name != name.strip():
            raise ValueError("プロファイルの名前は 1〜24 文字で付けてください (前後の空白なし)")

    def add_profile(self, name, copy=True):
        self._check_name(name)
        raw = self._read()
        profiles, active = self._profiles_raw(raw)
        if name in profiles:
            raise ValueError(f"同じ名前のプロファイルがあります: {name}")
        new = {"slider_mapping": {}}
        if copy:
            src = profiles[active]
            new["slider_mapping"] = dict(src.get("slider_mapping") or {})
            if src.get("slider_options"):
                new["slider_options"] = dict(src["slider_options"])
        profiles[name] = new
        raw["profiles"] = profiles
        raw["active_profile"] = active
        self._write(raw)

    def rename_profile(self, name, new):
        self._check_name(new)
        raw = self._read()
        profiles, active = self._profiles_raw(raw)
        if name not in profiles:
            raise ValueError(f"プロファイルがありません: {name}")
        if new in profiles and new != name:
            raise ValueError(f"同じ名前のプロファイルがあります: {new}")
        raw["profiles"] = {(new if k == name else k): v for k, v in profiles.items()}
        raw["active_profile"] = new if active == name else active
        self._write(raw)

    def delete_profile(self, name):
        raw = self._read()
        profiles, active = self._profiles_raw(raw)
        if name not in profiles:
            raise ValueError(f"プロファイルがありません: {name}")
        if name == active:
            raise ValueError("使用中のプロファイルは消せません。先に別のプロファイルに切り替えてください")
        del profiles[name]
        raw["profiles"] = profiles
        raw["active_profile"] = active
        self._write(raw)

    def update_profile(self, name, auto_apps=None, hotkey=None):
        raw = self._read()
        profiles, active = self._profiles_raw(raw)
        if name not in profiles:
            raise ValueError(f"プロファイルがありません: {name}")
        p = profiles[name]
        if auto_apps is not None:
            apps = []
            for a in auto_apps:
                a = str(a).strip().lower()
                if not EXE_RE.match(a):
                    raise ValueError(f"アプリの exe 名（例: valorant.exe）を入れてください: {a}" if not IS_MAC
                                     else f"アプリの名前（例: discord.app）を入れてください: {a}")
                if a not in apps:
                    apps.append(a)
            # 同じアプリは 1 つのプロファイルにだけ (どれに切り替えるか迷わないように)
            for k, other in profiles.items():
                if k != name and other.get("auto_apps"):
                    other["auto_apps"] = [x for x in other["auto_apps"] if x not in apps]
                    if not other["auto_apps"]:
                        other.pop("auto_apps")
            if apps:
                p["auto_apps"] = apps
            else:
                p.pop("auto_apps", None)
        if hotkey is not None:
            if hotkey:
                p["hotkey"] = hotkey
            else:
                p.pop("hotkey", None)
        raw["profiles"] = profiles
        raw["active_profile"] = active
        self._write(raw)

    def auto_profile_for(self, exe):
        for name, p in self.profiles.items():
            if exe in p["auto_apps"]:
                return name
        return None

    def changed_on_disk(self):
        try:
            return os.path.getmtime(self.path) != self.mtime
        except OSError:
            return False

    def tab_slots(self):
        return self._tab_slots

    def mapped_process_names(self):
        return self._mapped_names

    # ---------- スライダーごとの設定 ----------

    def glide(self, idx):
        """音量がついてくるまでの時間 (秒)。スライダーごとの指定があればそれ"""
        return self.sliders.get(idx, {}).get("glide", self.glide_default)

    def inverted(self, idx):
        """実際に反転するか。スライダーごとの指定があればそれだけを使う (全体の反転と重ねない)"""
        return self.sliders.get(idx, {}).get("invert", self.invert)

    def max_volume(self, idx):
        return self.sliders.get(idx, {}).get("max_volume", 100) / 100.0

    def unity(self, idx):
        u = self.sliders.get(idx, {}).get("unity_position")
        return None if u is None else u / 100.0

    def calibrated(self, idx, n):
        """生の値 n (0〜1023) → スライダーの位置 (0〜1)。端の位置を合わせていればその範囲で"""
        lo, hi = self.calibration.get(idx, leds.CAL_DEFAULT)
        return clamp((n - lo) / (hi - lo), 0.0, 1.0)

    def volume(self, idx, p):
        return slider_volume(p, self.max_volume(idx), self.unity(idx))

    def position(self, idx, v):
        return slider_position(v, self.max_volume(idx), self.unity(idx))


def parse_slider_options(raw):
    """config.yaml の slider_options を読む。おかしな値は捨てる / 範囲に収める"""
    result = {}
    if not isinstance(raw, dict):
        return result
    for k, v in raw.items():
        try:
            idx = int(k)
        except (TypeError, ValueError):
            continue
        if not isinstance(v, dict):
            continue
        o = {}
        if isinstance(v.get("invert"), bool):
            o["invert"] = v["invert"]
        if isinstance(v.get("max_volume"), (int, float)) and not isinstance(v.get("max_volume"), bool):
            o["max_volume"] = int(clamp(round(v["max_volume"]), *MAX_VOLUME_RANGE))
        if isinstance(v.get("unity_position"), (int, float)) and not isinstance(v.get("unity_position"), bool):
            o["unity_position"] = int(clamp(round(v["unity_position"]), *UNITY_RANGE))
        if isinstance(v.get("glide"), (int, float)) and not isinstance(v.get("glide"), bool):
            o["glide"] = parse_glide(v["glide"])
        if o:
            result[idx] = o
    return result


def parse_glide(v):
    try:
        return round(clamp(float(v), *GLIDE_RANGE), 2)
    except (TypeError, ValueError):
        return 0.0


def valid_target(t):
    return t in SPECIAL_TARGETS or bool(TAB_RE.match(t)) or bool(EXE_RE.match(t)) or bool(OBS_RE.match(t))
