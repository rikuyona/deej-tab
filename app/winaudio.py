"""Windows の音量操作 (pycaw)。COM を使うので、作ったスレッド (シリアルのスレッド) からだけ呼ぶ"""

import ctypes
import logging
import time

log = logging.getLogger("deej-tab")

SESSION_REFRESH_MIN = 5.0    # 秒。これより短い間隔ではセッション一覧を取り直さない
SESSION_REFRESH_MAX = 45.0   # 秒。これより古い一覧はスライダー操作時に取り直す


class WindowsAudio:
    """Windows の音量 (pycaw)。COM を使うので、作ったスレッド (シリアルのスレッド) からだけ呼ぶ"""

    def __init__(self):
        import comtypes
        from pycaw.pycaw import AudioUtilities
        comtypes.CoInitialize()
        self.AudioUtilities = AudioUtilities
        self.sessions = []
        self.last_refresh = 0.0
        self.original = {}      # deej-tab が最初に変える前の音量 {("master",) / ("mic",) / ("app", 名前): 値}
        self._meters = {}       # セッション・デバイスごとの音の大きさを読むインターフェース

    def _endpoint(self, device):
        # pycaw のバージョン差を吸収
        if hasattr(device, "EndpointVolume"):
            return device.EndpointVolume
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume
        iface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(iface, POINTER(IAudioEndpointVolume))

    def refresh(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_refresh < SESSION_REFRESH_MIN:
            return
        self.sessions = self.AudioUtilities.GetAllSessions()
        self.last_refresh = now
        # デバイス切替 (スピーカー↔ヘッドホン等) に追従できるよう、デバイス用メーターも取り直す
        self._meters.clear()

    def _session_name(self, s):
        try:
            if s.Process is None:
                return "system" if getattr(s, "ProcessId", 0) == 0 else None
            return s.Process.name().lower()
        except Exception:
            return None

    def _remember(self, key, getter):
        if key not in self.original:
            try:
                self.original[key] = float(getter())
            except Exception:
                pass

    def set_master(self, v):
        ep = self._endpoint(self.AudioUtilities.GetSpeakers())
        self._remember(("master",), ep.GetMasterVolumeLevelScalar)
        ep.SetMasterVolumeLevelScalar(v, None)

    def set_mic(self, v):
        ep = self._endpoint(self.AudioUtilities.GetMicrophone())
        self._remember(("mic",), ep.GetMasterVolumeLevelScalar)
        ep.SetMasterVolumeLevelScalar(v, None)

    def get_master(self):
        return float(self._endpoint(self.AudioUtilities.GetSpeakers()).GetMasterVolumeLevelScalar())

    def get_mic(self):
        return float(self._endpoint(self.AudioUtilities.GetMicrophone()).GetMasterVolumeLevelScalar())

    def _matching(self, names=None, mapped_names=None):
        """names に入っている (mapped_names を渡したら、そこに入っていない) セッションと名前"""
        if time.monotonic() - self.last_refresh > SESSION_REFRESH_MAX:
            self.refresh(force=True)
        else:
            self.refresh()
        for s in self.sessions:
            name = self._session_name(s)
            if name is None:
                continue
            if mapped_names is not None:
                if name == "system" or name in mapped_names:
                    continue
            elif name not in names:
                continue
            yield s, name

    def set_processes(self, names, v, mapped_names=None):
        """names: 対象プロセス名の集合。'system' を含めるとシステム音。
        mapped_names が与えられた場合は「そこに含まれない全セッション」(deej.unmapped)"""
        for attempt in range(2):
            try:
                for s, name in self._matching(names, mapped_names):
                    vol = s.SimpleAudioVolume
                    self._remember(("app", name), vol.GetMasterVolume)
                    vol.SetMasterVolume(v, None)
                return
            except Exception:
                # セッションが消えていた等。一覧を取り直して1回だけ再試行
                self.refresh(force=True)

    def get_process(self, name):
        """そのアプリの今の音量 (セッションがなければ None)"""
        for s, _ in self._matching({name}):
            try:
                return float(s.SimpleAudioVolume.GetMasterVolume())
            except Exception:
                return None
        return None

    def has_session(self, name):
        return any(True for _ in self._matching({name}))

    def restore(self):
        """覚えておいた「deej-tab が変える前」の音量に戻して、覚えたものは消す。
        全体の音量は今のまま (一時停止・終了した瞬間に急に大音量にならないように)"""
        original, self.original = self.original, {}
        original.pop(("master",), None)
        for key, v in original.items():
            try:
                if key == ("mic",):
                    self._endpoint(self.AudioUtilities.GetMicrophone()).SetMasterVolumeLevelScalar(v, None)
                else:
                    for s, _ in self._matching({key[1]}):
                        s.SimpleAudioVolume.SetMasterVolume(v, None)
            except Exception as e:
                log.warning("音量を元に戻せません (%s): %s", key, e)
        if original:
            log.info("音量を元に戻しました (%d か所)", len(original))

    # ---------- 音の大きさ (LED を音に合わせる時) ----------

    def _device_meter(self, key, get_device):
        # キャッシュにある間は毎回 GetSpeakers / GetMicrophone を呼ばない (15 回/秒で COM 生成を避ける)
        if key not in self._meters:
            from comtypes import CLSCTX_ALL
            from ctypes import POINTER, cast
            from pycaw.pycaw import IAudioMeterInformation
            device = get_device()
            dev = getattr(device, "_dev", device)
            iface = dev.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
            self._meters[key] = cast(iface, POINTER(IAudioMeterInformation))
        return self._meters[key]

    def _device_peak(self, key, get_device):
        # 定期的に取り直して既定デバイスの変更に追従する
        self.refresh()
        try:
            return float(self._device_meter(key, get_device).GetPeakValue())
        except Exception:
            self._meters.pop(key, None)
            return 0.0

    def peak_master(self):
        return self._device_peak("master", self.AudioUtilities.GetSpeakers)

    def peak_mic(self):
        return self._device_peak("mic", self.AudioUtilities.GetMicrophone)

    def peak(self, names=None, mapped_names=None):
        from pycaw.pycaw import IAudioMeterInformation
        best = 0.0
        try:
            for s, _ in self._matching(names, mapped_names):
                key = id(s)
                if key not in self._meters:
                    self._meters[key] = s._ctl.QueryInterface(IAudioMeterInformation)
                best = max(best, float(self._meters[key].GetPeakValue()))
        except Exception:
            pass
        return best

    def foreground_process_name(self):
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        hwnd = user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        import psutil
        try:
            return psutil.Process(pid.value).name().lower()
        except Exception:
            return None
