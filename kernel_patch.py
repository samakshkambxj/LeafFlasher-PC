import os
import shutil
import subprocess
import tempfile
import zipfile
from typing import Callable, Optional, Tuple


KERNEL_NAMES = (
    "Image.gz-dtb",
    "Image.gz",
    "Image.lz4-dtb",
    "Image.lz4",
    "Image-dtb",
    "Image",
    "zImage-dtb",
    "zImage",
    "kernel",
)


def find_magiskboot() -> Optional[str]:
    from shutil import which

    exe = "magiskboot.exe" if os.name == "nt" else "magiskboot"
    found = which(exe) or which("magiskboot")
    if found:
        return found

    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, exe),
        os.path.join(here, "magiskboot"),
        os.path.join(here, "bin", exe),
        os.path.join(here, "bin", "magiskboot"),
        os.path.join(here, "platform-tools", exe),
        os.path.join(here, "platform-tools", "magiskboot"),
    ]
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def is_anykernel_zip(path: str) -> bool:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
        return "anykernel.sh" in names or any(n.startswith("META-INF/com/google/android/update-binary") for n in names)
    except Exception:
        return False


def _pick_kernel_from_zip(zip_path: str) -> Optional[str]:
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
    lower_map = {n.lower(): n for n in names}

    # Prefer common AnyKernel locations, then any match
    search_dirs = ("", "kernel/", "split_img/", "zImage/", "Image/")
    for k in KERNEL_NAMES:
        lk = k.lower()
        for d in search_dirs:
            key = (d + lk).lower()
            if key in lower_map:
                return lower_map[key]
    for k in KERNEL_NAMES:
        lk = k.lower()
        for nlow, orig in lower_map.items():
            if os.path.basename(nlow) == lk:
                return orig
    return None


def extract_kernel_image(source_path: str, out_dir: str) -> str:
    """Returns path to extracted/raw kernel Image in out_dir."""
    src = os.path.abspath(source_path)
    if not os.path.isfile(src):
        raise FileNotFoundError(f"Kernel source not found: {src}")

    os.makedirs(out_dir, exist_ok=True)
    low = src.lower()

    if low.endswith(".zip") or is_anykernel_zip(src):
        member = _pick_kernel_from_zip(src)
        if not member:
            raise ValueError(
                "Could not find a kernel Image in the ZIP (looked for Image/Image.gz-dtb/zImage/kernel etc.)"
            )
        out_path = os.path.join(out_dir, os.path.basename(member))
        with zipfile.ZipFile(src, "r") as zf:
            with zf.open(member) as inp, open(out_path, "wb") as out:
                shutil.copyfileobj(inp, out)
        return out_path

    # Raw kernel image file
    base = os.path.basename(src)
    if not any(base.lower() == k.lower() or base.lower().endswith(k.lower()) for k in KERNEL_NAMES):
        # Still allow it - user may know what they're doing
        pass
    out_path = os.path.join(out_dir, base)
    shutil.copy2(src, out_path)
    return out_path


def _run_magiskboot(magiskboot: str, args: list[str], cwd: str, log_cb: Optional[Callable[[str], None]] = None) -> Tuple[int, str]:
    cmd = [magiskboot] + args
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    out = (proc.stdout or "").strip()
    if log_cb and out:
        for line in out.splitlines():
            log_cb(f"  magiskboot: {line}")
    return proc.returncode, out


def patch_boot_with_kernel(
    boot_img: str,
    kernel_source: str,
    output_path: Optional[str] = None,
    magiskboot_path: Optional[str] = None,
    work_dir: Optional[str] = None,
    log_cb: Optional[Callable[[str], None]] = None,
) -> str:
    """Patches a boot image with a kernel from AK3 zip or raw Image. Returns output boot image path."""
    boot_img = os.path.abspath(boot_img)
    if not os.path.isfile(boot_img):
        raise FileNotFoundError(f"Boot image not found: {boot_img}")

    magiskboot = magiskboot_path or find_magiskboot()
    if not magiskboot:
        raise FileNotFoundError(
            "magiskboot not found. Install Magisk magiskboot and make sure it's in PATH."
        )

    if output_path is None:
        base = os.path.splitext(os.path.basename(boot_img))[0]
        output_path = os.path.join(os.path.dirname(boot_img), f"{base}.kernel-patched.img")
    output_path = os.path.abspath(output_path)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    cleanup_work = False
    if work_dir is None:
        work_dir = tempfile.mkdtemp(prefix="lf-kernel-patch-")
        cleanup_work = True
    else:
        os.makedirs(work_dir, exist_ok=True)

    try:
        if log_cb:
            log_cb(f"Extracting kernel from {os.path.basename(kernel_source)}...")
        kernel_img = extract_kernel_image(kernel_source, os.path.join(work_dir, "kernel_src"))
        if log_cb:
            log_cb(f"Using kernel: {os.path.basename(kernel_img)}")

        boot_copy = os.path.join(work_dir, os.path.basename(boot_img))
        shutil.copy2(boot_img, boot_copy)

        if log_cb:
            log_cb(f"Unpacking {os.path.basename(boot_img)} with magiskboot...")
        rc, out = _run_magiskboot(magiskboot, ["unpack", boot_copy], work_dir, log_cb)
        if rc != 0:
            raise RuntimeError(f"magiskboot unpack failed: {out}")

        kernel_slot = os.path.join(work_dir, "kernel")
        if not os.path.exists(kernel_slot):
            # Some images may have different layout; still try common names
            for cand in ("kernel", "kernel_dtb", "kernel.gz"):
                p = os.path.join(work_dir, cand)
                if os.path.exists(p):
                    kernel_slot = p
                    break
        if not os.path.exists(kernel_slot):
            raise RuntimeError("magiskboot unpack did not produce a kernel file")

        shutil.copy2(kernel_img, kernel_slot)
        if log_cb:
            log_cb("Repacking boot image with magiskboot...")
        rc, out = _run_magiskboot(magiskboot, ["repack", boot_copy], work_dir, log_cb)
        if rc != 0:
            raise RuntimeError(f"magiskboot repack failed: {out}")

        new_boot = os.path.join(work_dir, "new-boot.img")
        if not os.path.isfile(new_boot):
            # some builds output differently; look for new-boot*.img
            for n in os.listdir(work_dir):
                if n.startswith("new-boot") and n.endswith(".img"):
                    new_boot = os.path.join(work_dir, n)
                    break
        if not os.path.isfile(new_boot):
            raise RuntimeError("magiskboot repack did not produce new-boot.img")

        shutil.copy2(new_boot, output_path)
        if log_cb:
            log_cb(f"Patched boot image: {output_path}")
        return output_path
    finally:
        if cleanup_work:
            shutil.rmtree(work_dir, ignore_errors=True)
