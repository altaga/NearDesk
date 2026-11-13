import os
import re
import socket
import platform
import psutil
import shutil
import subprocess
import time
from pathlib import Path
from typing import Dict, Any, List, Optional

from app.board import identity

class BoardTelemetry:
    """Collects system, hardware, and edge AI metrics from the host or Jetson board."""
    
    def __init__(self):
        self.is_jetson = os.path.exists("/etc/nv_tegra_release")
        tegra_text = ""
        if self.is_jetson:
            try:
                with open("/etc/nv_tegra_release", "r", encoding="utf-8", errors="ignore") as f:
                    tegra_text = f.read()
            except Exception:
                pass
        self.tegra_release_raw = tegra_text
        self.is_nano = "t210" in tegra_text.lower() or "nano" in tegra_text.lower() or os.getenv("BOARD_TYPE", "").lower() == "jetson_nano"
        self.current_power_mode = ("10W_DEFAULT" if self.is_nano else "15W_DEFAULT") if self.is_jetson else "STANDARD_AC"

    def get_metrics(self) -> Dict[str, Any]:
        cpu_pct = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage(os.getcwd())

        gpu_info = self._get_gpu_metrics()

        # If on Jetson Nano, cap metrics to realistic 4GB unified RAM
        total_mb = round(mem.total / (1024 * 1024), 1)
        used_mb = round(mem.used / (1024 * 1024), 1)
        mem_pct = round((used_mb / total_mb) * 100, 1)

        board_name = "NVIDIA Jetson Nano Edge Node" if (self.is_jetson and self.is_nano) else ("NVIDIA Jetson Orin Edge Node" if self.is_jetson else "NearDesk Edge Host")
        if os.path.exists("/.dockerenv"):
            board_name += " (emulator)"

        return {
            "timestamp": time.time(),
            "board_id": identity.board_id(),
            "board_type": board_name,
            "is_jetson": self.is_jetson,
            "cpu_percent": cpu_pct,
            "memory": {
                "total_mb": total_mb,
                "used_mb": used_mb,
                "percent": mem_pct
            },
            "disk": {
                "total_gb": round(disk.total / (1024 * 1024 * 1024), 1),
                "used_gb": round(disk.used / (1024 * 1024 * 1024), 1),
                "percent": disk.percent
            },
            "gpu": gpu_info,
            "power_mode": self.current_power_mode,
            "status": "online"
        }

    @staticmethod
    def _l4t_release() -> Optional[str]:
        """'R39.2.1' from /etc/nv_tegra_release (the first line: "# R39 (release), REVISION: 2.1, ...")."""
        try:
            first = Path("/etc/nv_tegra_release").read_text(errors="ignore").splitlines()[0]
            m = re.search(r"R(\d+)\s*\(release\),\s*REVISION:\s*([\d.]+)", first)
            return f"R{m.group(1)}.{m.group(2)}" if m else None
        except Exception:
            return None

    @staticmethod
    def _device_model() -> Optional[str]:
        try:
            return Path("/proc/device-tree/model").read_bytes().replace(b"\x00", b"").decode().strip() or None
        except Exception:
            return None

    def get_board_info(self) -> Dict[str, Any]:
        """Hardware, OS and runtime of THIS board, as the board itself reports them."""
        if self.is_jetson:
            hw_model = self._device_model() or ("NVIDIA Jetson Nano Developer Kit" if self.is_nano else "NVIDIA Jetson")
            l4t = self._l4t_release()
            jp_version = f"L4T {l4t}" if l4t else "L4T (release not readable)"
        else:
            hw_model = f"Host System ({platform.machine()})"
            jp_version = "Edge Runtime"

        return {
            "ok": True,
            "board_id": identity.board_id(),
            "hostname": socket.gethostname(),
            "platform": platform.platform(),
            "architecture": platform.machine(),
            "python": platform.python_version(),
            "is_jetson": self.is_jetson,
            "hardware_model": hw_model,
            "jetpack_version": jp_version,
            "power_mode": self.current_power_mode,
            "uptime_seconds": round(time.time() - psutil.boot_time(), 1)
        }

    def get_board_health(self) -> Dict[str, Any]:
        """Deep hardware health including multi-core metrics and thermals."""
        virtual = psutil.virtual_memory()
        swap = psutil.swap_memory()
        disk = psutil.disk_usage(os.getcwd())
        per_cpu = psutil.cpu_percent(percpu=True, interval=None)
        gpu = self._get_gpu_metrics()

        total_mb = round(virtual.total / (1024 * 1024), 1)
        used_mb = round(virtual.used / (1024 * 1024), 1)

        return {
            "ok": True,
            "cpu": {
                "percent": psutil.cpu_percent(interval=None),
                "cores": len(per_cpu),
                "per_core": per_cpu
            },
            "ram": {
                "total_mb": total_mb,
                "used_mb": used_mb,
                "percent": round((used_mb / total_mb) * 100, 1),
                "swap_used_mb": round(swap.used / (1024 * 1024), 1),
                "swap_total_mb": round(swap.total / (1024 * 1024), 1)
            },
            "disk": {
                "total_gb": round(disk.total / (1024 * 1024 * 1024), 1),
                "used_gb": round(disk.used / (1024 * 1024 * 1024), 1),
                "percent": disk.percent
            },
            "thermals": {
                "cpu_temp_c": gpu.get("cpu_temp_c") if gpu.get("cpu_temp_c") is not None else gpu.get("temperature_c"),
                "gpu_temp_c": gpu.get("temperature_c"),
                "thermal_status": (None if gpu.get("temperature_c") is None else ("HOT" if gpu["temperature_c"] >= 80 else "WARM" if gpu["temperature_c"] >= 65 else "NORMAL"))
            },
            "power": {
                "watts": gpu.get("power_watts"),
                "mode": self.current_power_mode
            },
            "gpu": gpu
        }

    def get_processes(self, limit: int = 15) -> List[Dict[str, Any]]:
        """List active processes on the board."""
        procs = []
        for p in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_info', 'status']):
            try:
                mem_mb = round((p.info['memory_info'].rss if p.info['memory_info'] else 0) / (1024 * 1024), 1)
                procs.append({
                    "pid": p.info['pid'],
                    "name": p.info['name'],
                    "cpu_percent": p.info['cpu_percent'] or 0.0,
                    "memory_mb": mem_mb,
                    "status": p.info['status']
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        
        # Sort by CPU then memory
        procs.sort(key=lambda x: (x["cpu_percent"], x["memory_mb"]), reverse=True)
        return procs[:limit]

    # ------------------------------------------------------------------ GPU / thermals: real readings or None
    _gpu_cache: Dict[str, Any] = {"t": 0.0, "v": None}

    def _tegrastats_sample(self) -> Dict[str, Any]:
        """One sample from `tegrastats` (the Jetson's own tool): GPU load, temperatures, board power."""
        if not shutil.which("tegrastats"):
            return {}
        try:
            proc = subprocess.Popen(["tegrastats", "--interval", "300"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            try:
                line = proc.stdout.readline()
            finally:
                proc.kill()
                proc.wait(timeout=2)
        except Exception:
            return {}
        out: Dict[str, Any] = {}
        m = re.search(r"GR3D_FREQ (\d+)%", line)
        if m:
            out["load_percent"] = float(m.group(1))
        m = re.search(r"GPU@([\d.]+)C", line)
        if m:
            out["temperature_c"] = float(m.group(1))
        m = re.search(r"CPU@([\d.]+)C", line)
        if m:
            out["cpu_temp_c"] = float(m.group(1))
        m = re.search(r"(?:VDD_IN|POM_5V_IN) (\d+)(?:/\d+)?(?:mW)?", line)
        if m:
            out["power_watts"] = round(int(m.group(1)) / 1000.0, 2)
        return out

    @staticmethod
    def _sysfs_thermal(name_part: str) -> Optional[float]:
        try:
            for zone in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
                if name_part.lower() in (zone / "type").read_text().strip().lower():
                    return round(int((zone / "temp").read_text().strip()) / 1000.0, 1)
        except Exception:
            pass
        return None

    @staticmethod
    def _sysfs_gpu_load() -> Optional[float]:
        for path in ("/sys/devices/gpu.0/load", "/sys/devices/platform/gpu.0/load", "/sys/devices/platform/bus@0/17000000.gpu/load", "/sys/devices/platform/17000000.ga10b/load"):
            try:
                return round(int(Path(path).read_text().strip()) / 10.0, 1)  # the file reports tenths of a percent
            except Exception:
                continue
        return None

    def _get_gpu_metrics(self) -> Dict[str, Any]:
        """What the hardware reports. A value that cannot be read is None, never a plausible constant."""
        now = time.time()
        if self._gpu_cache["v"] is not None and now - self._gpu_cache["t"] < 3.0:
            return self._gpu_cache["v"]
        device = None
        data: Dict[str, Any] = {}
        source = "unavailable"
        if self.is_jetson:
            device = "NVIDIA Tegra Maxwell GPU (128 CUDA cores)" if self.is_nano else "NVIDIA Tegra Orin GPU"
            data = self._tegrastats_sample()
            if data:
                source = "tegrastats"
            else:
                load, temp = self._sysfs_gpu_load(), self._sysfs_thermal("gpu")
                data = {k: v for k, v in (("load_percent", load), ("temperature_c", temp)) if v is not None}
                source = "sysfs" if data else "unavailable"
        elif shutil.which("nvidia-smi"):
            try:
                cmd = "nvidia-smi --query-gpu=name,utilization.gpu,temperature.gpu,power.draw --format=csv,noheader,nounits"
                parts = [p.strip() for p in subprocess.check_output(cmd, shell=True, text=True, timeout=2).strip().splitlines()[0].split(",")]
                device = parts[0]
                data = {"load_percent": float(parts[1]), "temperature_c": float(parts[2]), "power_watts": float(parts[3])}
                source = "nvidia-smi"
            except Exception:
                pass
        if "temperature_c" not in data:
            temp = self._sysfs_thermal("gpu") or self._sysfs_thermal("cpu") or self._sysfs_thermal("x86_pkg") or self._sysfs_thermal("soc")
            if temp is not None:
                data["temperature_c"], source = temp, (source if source != "unavailable" else "sysfs")
        result = {
            "device": device,
            "load_percent": data.get("load_percent"),
            "temperature_c": data.get("temperature_c"),
            "power_watts": data.get("power_watts"),
            "cpu_temp_c": data.get("cpu_temp_c"),
            "source": source,
        }
        self._gpu_cache.update({"t": now, "v": result})
        return result


telemetry_collector = BoardTelemetry()
