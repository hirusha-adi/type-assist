"""Read GPU memory attributed to the recognizer on its selected Vulkan device."""


def gpu_memory_bytes(pid: int, device_uuid: str | None) -> int | None:
    """Return driver-reported bytes, or None when telemetry is unavailable."""
    if not device_uuid:
        return None

    import pynvml

    try:
        pynvml.nvmlInit()
        try:
            device = pynvml.nvmlDeviceGetHandleByUUID("GPU-" + device_uuid.removeprefix("GPU-"))
            return _process_memory(pynvml, device, pid)
        finally:
            pynvml.nvmlShutdown()
    except (pynvml.NVMLError, OSError):
        return None


def _process_memory(nvml, device, pid: int) -> int | None:
    readings = []
    complete = True
    for query in (nvml.nvmlDeviceGetGraphicsRunningProcesses, nvml.nvmlDeviceGetComputeRunningProcesses):
        try:
            processes = query(device)
        except nvml.NVMLError:
            complete = False
            continue
        for process in processes:
            if process.pid == pid:
                if process.usedGpuMemory is None:
                    complete = False
                else:
                    readings.append(process.usedGpuMemory)
    # Each NVML list reports the process's entire allocation on the device.
    # A Vulkan worker can appear in both lists during the same poll.
    return max(readings, default=0 if complete else None)
