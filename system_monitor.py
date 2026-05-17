import psutil
import time
import json
import os

try:
    import pynvml
    pynvml.nvmlInit()
    HAS_NVML = True
except Exception:
    HAS_NVML = False

import subprocess

def get_ram_slots():
    try:
        cmd = 'powershell -Command "Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity, DeviceLocator, Manufacturer, Speed | ConvertTo-Json"'
        result = subprocess.check_output(cmd, shell=True).decode('utf-8')
        data = json.loads(result)
        if isinstance(data, dict): return [data]
        return data
    except Exception:
        return []

def get_detailed_stats():
    stats = {}

    # CPU - Detalhado
    stats['cpu'] = {
        'total_percent': psutil.cpu_percent(interval=None),
        'per_core_percent': psutil.cpu_percent(interval=None, percpu=True),
        'frequency': psutil.cpu_freq()._asdict() if psutil.cpu_freq() else None,
        'stats': psutil.cpu_stats()._asdict(),
        'count_logical': psutil.cpu_count(),
        'count_physical': psutil.cpu_count(logical=False),
        'load_avg': os.getloadavg() if hasattr(os, 'getloadavg') else 'N/A'
    }

    # Memória - RAM e Swap
    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()
    stats['memory'] = {
        'virtual': mem._asdict(),
        'swap': swap._asdict(),
        'slots': get_ram_slots()
    }

    # Discos - Uso e I/O
    stats['disk'] = {
        'partitions': [p._asdict() for p in psutil.disk_partitions()],
        'usage': {p.mountpoint: psutil.disk_usage(p.mountpoint)._asdict() for p in psutil.disk_partitions() if 'cdrom' not in p.opts},
        'io_counters': psutil.disk_io_counters()._asdict() if psutil.disk_io_counters() else None
    }

    # Rede - Interfaces e I/O
    stats['network'] = {
        'io_counters': psutil.net_io_counters()._asdict(),
        'interfaces_stats': {k: v._asdict() for k, v in psutil.net_if_stats().items()},
        'connections_count': len(psutil.net_connections())
    }

    # GPU (NVIDIA)
    if HAS_NVML:
        try:
            device_count = pynvml.nvmlDeviceGetCount()
            gpus = []
            for i in range(device_count):
                handle = pynvml.nvmlDeviceGetHandleByIndex(i)
                info = pynvml.nvmlDeviceGetMemoryInfo(handle)
                util = pynvml.nvmlDeviceGetUtilizationRates(handle)
                temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                gpus.append({
                    'index': i,
                    'name': pynvml.nvmlDeviceGetName(handle),
                    'memory': {'total': info.total, 'free': info.free, 'used': info.used},
                    'utilization': {'gpu': util.gpu, 'memory': util.memory},
                    'temperature': temp
                })
            stats['gpu'] = gpus
        except Exception as e:
            stats['gpu_error'] = str(e)

    # Sensores (Bateria e Fans se disponível)
    if hasattr(psutil, 'sensors_battery'):
        batt = psutil.sensors_battery()
        stats['battery'] = batt._asdict() if batt else None
        
    return stats

if __name__ == "__main__":
    print("Iniciando monitoramento profundo de hardware...")
    try:
        while True:
            data = get_detailed_stats()
            # Limpar tela (opcional)
            # os.system('cls' if os.name == 'nt' else 'clear')
            
            # Print formatado
            print("\n" + "="*50)
            print(f"SNAPSHOT DE HARDWARE - {time.strftime('%H:%M:%S')}")
            print("="*50)
            
            print(f"CPU Total: {data['cpu']['total_percent']}%")
            print(f"RAM Usada: {data['memory']['virtual']['percent']}%")
            if 'gpu' in data:
                for g in data['gpu']:
                    print(f"GPU {g['index']} ({g['name']}): {g['utilization']['gpu']}% | Temp: {g['temperature']}°C")
            
            print("\n[Pressione Ctrl+C para parar]")
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nMonitoramento encerrado.")
