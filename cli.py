#!/usr/bin/env python3

import argparse
import os
import sys
import time
from typing import List, Optional

from flash_engine import (
    ExtraOverride,
    FlashPlanOptions,
    RomPartitionItem,
    execute_rom_flash,
    index_rom_folder,
    merge_rom_items_with_overrides,
    plan_rom_flash_steps,
)
from payload_dumper import (
    ZipPartitionEntry,
    extract_full_rom_zip,
    extract_selected_partitions,
    inspect_rom_archive,
)
from pt_bridge import (
    adb_sideload_zip,
    detect_connected_device,
    fastboot_command,
    fastboot_flash_file,
    fastboot_getvars,
    run_tool,
)
from usb_transport import DeviceMode


def _log(msg: str):
    print(msg, flush=True)


def _cancelled(flag: List[bool]) -> bool:
    return bool(flag and flag[0])


def _make_cancel_flag() -> List[bool]:
    return [False]


def _fmt_bytes(n: int) -> str:
    if n >= 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024 * 1024):.2f} GB"
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MB"
    if n >= 1024:
        return f"{n / 1024:.2f} KB"
    return f"{n} B"


def _print_progress(prefix: str, done: int, total: int, speed_mb_s: float = 0.0):
    total = max(1, total)
    pct = max(0, min(100, int((done * 100) / total)))
    speed = f"  {speed_mb_s:.1f} MB/s" if speed_mb_s > 0 else ""
    end = "\n" if done >= total else "\r"
    print(f"{prefix} {pct:3d}% ({_fmt_bytes(done)}/{_fmt_bytes(total)}){speed}   ", end=end, flush=True)


def cmd_devices(_args):
    mode, info = detect_connected_device()
    if mode == DeviceMode.DISCONNECTED or info is None:
        print("No device connected")
        return 1
    print(f"Mode: {mode.value}")
    print(f"Product: {info.product}")
    if info.current_slot:
        print(f"Slot: {info.current_slot}")
    print(f"Userspace: {'yes' if info.is_userspace else 'no'}")
    if info.unlocked:
        print(f"Unlocked: {info.unlocked}")
    if info.max_download_size:
        print(f"Max download: {_fmt_bytes(info.max_download_size)}")
    return 0


def cmd_info(args):
    mode, info = detect_connected_device()
    if not mode.is_fastboot:
        print("Device is not in fastboot/fastbootd mode", file=sys.stderr)
        return 1
    vmap = fastboot_getvars()
    if not vmap:
        print("No fastboot variables returned", file=sys.stderr)
        return 1
    for k in sorted(vmap.keys()):
        print(f"{k}: {vmap[k]}")
    return 0


def _resolve_rom_items(source: str, cancel: List[bool]) -> List[RomPartitionItem]:
    src = os.path.abspath(source)
    if os.path.isdir(src):
        _log(f"Indexing ROM folder: {src}")
        return index_rom_folder(src)

    if not os.path.isfile(src):
        raise FileNotFoundError(f"ROM source not found: {src}")

    low = src.lower()
    out_dir = os.path.join(
        os.path.expanduser("~"),
        "Downloads",
        "LeafFlasher",
        "unpacked_" + os.path.splitext(os.path.basename(src))[0][:40],
    )
    if low.endswith(".zip") or low.endswith(".bin"):
        _log(f"Extracting {os.path.basename(src)} -> {out_dir}")

        def prog(done, total, speed, label):
            if _cancelled(cancel):
                raise InterruptedError("Cancelled")
            _print_progress(f"Extract {label}:", done, total, speed)

        extract_full_rom_zip(src, out_dir, progress_cb=prog, cancel_flag=lambda: _cancelled(cancel))
        print()
    else:
        raise ValueError("ROM source must be a .zip, .bin (payload), or extracted folder")

    return index_rom_folder(out_dir)


def _detect_flash_plan_context(item_map, opts):
    mode, info = detect_connected_device()
    vmap = {}
    if mode.is_fastboot:
        vmap = fastboot_getvars()

    is_ab = bool(info and info.current_slot) or (str(vmap.get("slot-count", "")).strip().isdigit() and int(vmap.get("slot-count", "0")) >= 2)
    fastbootd_items = [i for i in item_map.values() if i.flash_in_fastbootd]
    is_userspace_raw = vmap.get("is-userspace", "").lower()
    super_name = vmap.get("super-partition-name", "")
    has_dlkm_or_ext = any(
        i.stem.endswith("_dlkm") or i.stem in ("product", "system_ext", "odm", "super", "super_empty", "mi_ext")
        for i in fastbootd_items
    )
    has_dynamic = (is_userspace_raw in ("yes", "no")) or bool(super_name) or has_dlkm_or_ext
    legacy_non_dynamic = (not has_dynamic and bool(fastbootd_items) and not (info and info.is_userspace))

    slotted_override = {}
    if is_ab:
        for it in item_map.values():
            if it.stem not in {"userdata", "metadata", "cache", "super", "super_empty", "persist", "cust", "splash", "misc", "frp"} and not it.flash_in_fastbootd:
                hs = vmap.get(f"has-slot:{it.stem}", "").lower()
                if hs in ("yes", "no"):
                    slotted_override[it.stem] = (hs == "yes")

    return {
        "mode": mode,
        "info": info,
        "is_ab": is_ab,
        "legacy_non_dynamic": legacy_non_dynamic,
        "slotted_override": slotted_override,
    }


def cmd_flash(args):
    cancel = _make_cancel_flag()
    try:
        rom_items = _resolve_rom_items(args.source, cancel)
        if not rom_items:
            print("No partition images found in ROM source", file=sys.stderr)
            return 1

        opts = FlashPlanOptions(
            slot_mode=args.slot,
            reboot_after=args.reboot,
            wipe_data=args.wipe,
            disable_verity=args.disable_verity,
        )
        for f in (args.extra or []):
            stem = os.path.splitext(os.path.basename(f))[0].lower()
            if args.extra_part:
                stem = args.extra_part.lower()
            opts.extra_files.append(ExtraOverride(os.path.abspath(f), stem))

        if args.kernel:
            from kernel_patch import patch_boot_with_kernel, find_magiskboot

            target_stem = "boot"
            boot_item = next((it for it in rom_items if it.stem == target_stem), None)
            if boot_item is None:
                print(f"Could not find {target_stem}.img in ROM to patch kernel", file=sys.stderr)
                return 1
            mb = find_magiskboot()
            if not mb:
                print("magiskboot not found in PATH; required for --kernel", file=sys.stderr)
                return 1
            out_dir = os.path.join(os.path.expanduser("~"), "Downloads", "LeafFlasher", "patched")
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, f"{target_stem}.kernel-patched.img")
            patched = patch_boot_with_kernel(
                boot_item.file_path,
                args.kernel,
                output_path=out_path,
                magiskboot_path=mb,
                log_cb=_log,
            )
            opts.extra_files = [x for x in opts.extra_files if x.target_stem != target_stem]
            opts.extra_files.append(ExtraOverride(patched, target_stem))
            _log(f"Kernel patched into {target_stem}.img")

        item_map = merge_rom_items_with_overrides(rom_items, opts)
        ctx = _detect_flash_plan_context(item_map, opts)
        _, planned = plan_rom_flash_steps(
            item_map,
            opts,
            legacy_non_dynamic=ctx["legacy_non_dynamic"],
            is_ab=ctx["is_ab"],
            slotted_override=ctx["slotted_override"] or None,
        )
        _log(f"Planned {len(planned)} flash step(s)")
        for part, item, need_fd, wipe_super in planned:
            mode = "wipe-super" if wipe_super else ("fastbootd" if need_fd else "bootloader")
            _log(f"  - {part} [{mode}] ({_fmt_bytes(item.size_bytes)}) from {os.path.basename(item.file_path)}")

        if args.dry_run:
            if not ctx["mode"].is_fastboot:
                _log("Note: device not in fastboot mode; plan is best-effort.")
            return 0

        def progress_cb(idx, total, label, done, tot):
            prefix = f"[{idx + 1}/{total}] {label}"
            _print_progress(prefix, done, tot, 0.0)

        def status_cb(mode, info):
            name = info.product if info else mode.value
            _log(f"Device: {mode.value} ({name})")

        execute_rom_flash(
            rom_items,
            opts,
            log_cb=_log,
            progress_cb=progress_cb,
            pause_flag=lambda: False,
            cancel_flag=lambda: _cancelled(cancel),
            proc_holder=[None],
            status_cb=status_cb,
        )
        print()
        _log("Flash completed")
        return 0
    except KeyboardInterrupt:
        cancel[0] = True
        print("\nCancelled", file=sys.stderr)
        return 130
    except Exception as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1


def cmd_partition(args):
    file_path = os.path.abspath(args.image)
    if not os.path.isfile(file_path):
        print(f"Image not found: {file_path}", file=sys.stderr)
        return 1
    cancel = _make_cancel_flag()
    try:
        def prog(done, total):
            _print_progress(f"Flash {args.partition}:", done, total)

        ok, msg = fastboot_flash_file(
            partition=args.partition,
            file_path=file_path,
            disable_verity=args.disable_verity,
            log_cb=_log,
            progress_cb=prog,
            proc_holder=[None],
            cancel_flag=lambda: _cancelled(cancel),
        )
        print()
        if ok:
            _log(f"Flashed {args.partition}: {msg}")
            return 0
        print(f"Failed flashing {args.partition}: {msg}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        cancel[0] = True
        print("\nCancelled", file=sys.stderr)
        return 130


def cmd_sideload(args):
    zip_path = os.path.abspath(args.zip)
    if not os.path.isfile(zip_path):
        print(f"ZIP not found: {zip_path}", file=sys.stderr)
        return 1
    cancel = _make_cancel_flag()
    try:
        def prog(done, total):
            _print_progress("Sideload:", done, total)

        ok, msg = adb_sideload_zip(
            zip_path=zip_path,
            progress_cb=prog,
            log_cb=_log,
            proc_holder=[None],
            cancel_flag=lambda: _cancelled(cancel),
        )
        print()
        if ok:
            _log(msg)
            return 0
        print(msg, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        cancel[0] = True
        print("\nCancelled", file=sys.stderr)
        return 130


def cmd_reboot(args):
    target = args.target
    if target == "system":
        cmd = ["reboot"]
    elif target == "bootloader":
        cmd = ["reboot", "bootloader"]
    elif target == "fastbootd":
        cmd = ["reboot", "fastboot"]
    elif target == "recovery":
        cmd = ["reboot", "recovery"]
    elif target == "sideload":
        ok, msg = run_tool("adb", ["reboot", "sideload"], timeout=20.0)[:2]
        if ok == 0:
            _log("Reboot to sideload requested")
            return 0
        print(msg, file=sys.stderr)
        return 1
    else:
        print(f"Unknown reboot target: {target}", file=sys.stderr)
        return 1

    ok, msg = fastboot_command(cmd, timeout=20.0)
    if ok:
        _log(f"Reboot to {target} requested")
        return 0
    print(msg, file=sys.stderr)
    return 1


def cmd_set_active(args):
    slot = args.slot.lower()
    if slot not in ("a", "b"):
        print("Slot must be a or b", file=sys.stderr)
        return 1
    ok, msg = fastboot_command(["set_active", slot], timeout=15.0)
    if ok:
        _log(f"Active slot set to {slot.upper()}")
        return 0
    print(msg, file=sys.stderr)
    return 1


def cmd_erase(args):
    op = args.operation
    part = args.partition
    ok, msg = fastboot_command([op, part], timeout=60.0)
    if ok:
        _log(f"{op} {part}: OK")
        return 0
    print(msg, file=sys.stderr)
    return 1


def cmd_payload_inspect(args):
    archive = os.path.abspath(args.archive)
    if not os.path.isfile(archive):
        print(f"Archive not found: {archive}", file=sys.stderr)
        return 1
    entries = inspect_rom_archive(archive)
    if not entries:
        print("No entries found")
        return 1
    for e in entries:
        print(f"{e.origin:14}  {e.output_file_name:32}  {_fmt_bytes(e.size_bytes):>10}  {e.name}")
    return 0


def cmd_payload_extract(args):
    archive = os.path.abspath(args.archive)
    if not os.path.isfile(archive):
        print(f"Archive not found: {archive}", file=sys.stderr)
        return 1
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    cancel = _make_cancel_flag()
    try:
        entries = inspect_rom_archive(archive)
        if args.partitions:
            wanted = {p.lower() for p in args.partitions}
            selected = [e for e in entries if e.name.lower() in wanted or e.output_file_name.lower() in wanted]
            missing = wanted - {e.name.lower() for e in selected} - {e.output_file_name.lower() for e in selected}
            if missing:
                print(f"Missing partitions: {', '.join(sorted(missing))}", file=sys.stderr)
                return 1
        else:
            selected = [e for e in entries if e.origin == "PAYLOAD_BIN"] or entries

        def prog(done, total, speed, label):
            _print_progress(f"Extract {label}:", done, total, speed)

        if args.partitions:
            out = extract_selected_partitions(archive, selected, out_dir, progress_cb=prog, cancel_flag=lambda: _cancelled(cancel))
        else:
            out = extract_full_rom_zip(archive, out_dir, progress_cb=prog, cancel_flag=lambda: _cancelled(cancel))
        print()
        _log(f"Extracted {len(out)} file(s) to {out_dir}")
        return 0
    except KeyboardInterrupt:
        cancel[0] = True
        print("\nCancelled", file=sys.stderr)
        return 130
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_fastboot(args):
    cmd = list(args.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("Usage: leafflasher fastboot <args...>", file=sys.stderr)
        return 2
    rc, out = run_tool("fastboot", cmd, timeout=args.timeout)
    if out:
        print(out)
    return 0 if rc == 0 else 1


def cmd_adb(args):
    cmd = list(args.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("Usage: leafflasher adb <args...>", file=sys.stderr)
        return 2
    rc, out = run_tool("adb", cmd, timeout=args.timeout)
    if out:
        print(out)
    return 0 if rc == 0 else 1


def cmd_tui(_args):
    from tui import main as tui_main

    tui_main()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="leafflasher", description="Leaf Flasher PC CLI")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("devices", help="Detect connected device")
    s.set_defaults(func=cmd_devices)

    s = sub.add_parser("info", help="Show fastboot getvar all")
    s.set_defaults(func=cmd_info)

    s = sub.add_parser("flash", help="Flash a ROM (.zip, payload.bin, or extracted folder)")
    s.add_argument("source", help="ROM .zip, payload.bin, or folder")
    s.add_argument("--slot", choices=["a", "b", "ab"], default="a", help="Target slot")
    s.add_argument("--reboot", choices=["system", "bootloader", "stay"], default="system")
    s.add_argument("--wipe", action="store_true", help="Wipe userdata/metadata/cache")
    s.add_argument("--disable-verity", action="store_true", help="Disable vbmeta verity/verification")
    s.add_argument("--extra", action="append", default=[], help="Extra image to flash (repeatable)")
    s.add_argument("--extra-part", help="Partition name for --extra image(s)")
    s.add_argument("--kernel", help="AnyKernel3 ZIP or kernel Image to patch into boot.img via magiskboot")
    s.add_argument("--dry-run", action="store_true", help="Plan only, do not flash")
    s.set_defaults(func=cmd_flash)

    s = sub.add_parser("partition", help="Flash a single partition image")
    s.add_argument("partition", help="Partition name (e.g. boot, vbmeta)")
    s.add_argument("image", help="Image file path")
    s.add_argument("--disable-verity", action="store_true")
    s.set_defaults(func=cmd_partition)

    s = sub.add_parser("sideload", help="ADB sideload a ZIP")
    s.add_argument("zip", help="ZIP file path")
    s.set_defaults(func=cmd_sideload)

    s = sub.add_parser("reboot", help="Reboot device")
    s.add_argument("target", choices=["system", "bootloader", "fastbootd", "recovery", "sideload"])
    s.set_defaults(func=cmd_reboot)

    s = sub.add_parser("set-active", help="Set active fastboot slot")
    s.add_argument("slot", choices=["a", "b", "A", "B"])
    s.set_defaults(func=cmd_set_active)

    s = sub.add_parser("erase", help="Erase/format a fastboot partition")
    s.add_argument("partition")
    s.add_argument("--operation", choices=["erase", "format"], default="erase")
    s.set_defaults(func=cmd_erase)

    s = sub.add_parser("payload", help="Inspect or extract payload/ROM archives")
    ps = s.add_subparsers(dest="payload_cmd", required=True)

    si = ps.add_parser("inspect", help="List partitions in a payload.bin or ROM zip")
    si.add_argument("archive")
    si.set_defaults(func=cmd_payload_inspect)

    se = ps.add_parser("extract", help="Extract partitions from payload.bin or ROM zip")
    se.add_argument("archive")
    se.add_argument("--out", default="extracted", help="Output directory")
    se.add_argument("--partitions", nargs="*", help="Partition names to extract (default: all)")
    se.set_defaults(func=cmd_payload_extract)

    s = sub.add_parser("fastboot", help="Run a raw fastboot command via bundled platform-tools")
    s.add_argument("--timeout", type=float, default=120.0)
    s.add_argument("args", nargs=argparse.REMAINDER)
    s.set_defaults(func=cmd_fastboot)

    s = sub.add_parser("adb", help="Run a raw adb command via bundled platform-tools")
    s.add_argument("--timeout", type=float, default=120.0)
    s.add_argument("args", nargs=argparse.REMAINDER)
    s.set_defaults(func=cmd_adb)

    s = sub.add_parser("tui", help="Open the terminal UI")
    s.set_defaults(func=cmd_tui)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    raw = sys.argv[1:] if argv is None else list(argv)
    if not raw:
        parser.print_help()
        return 0
    args = parser.parse_args(raw)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
