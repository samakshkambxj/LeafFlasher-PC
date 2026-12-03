#!/usr/bin/env python3

import os
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Log,
    ProgressBar,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from flash_engine import (
    ExtraOverride,
    FlashPlanOptions,
    execute_rom_flash,
    index_rom_folder,
    merge_rom_items_with_overrides,
    plan_rom_flash_steps,
)
from payload_dumper import extract_full_rom_zip, extract_selected_partitions, inspect_rom_archive
from pt_bridge import (
    adb_sideload_zip,
    detect_connected_device,
    fastboot_command,
    fastboot_flash_file,
    fastboot_getvars,
    run_tool,
)
from usb_transport import DeviceMode


@dataclass
class DeviceState:
    mode: DeviceMode = DeviceMode.DISCONNECTED
    info: object = None


class LeafFlasherTUI(App):
    CSS = """
    Screen { layout: vertical; }
    #status { height: 3; border: round $accent; padding: 0 1; }
    #main { height: 1fr; }
    #log { height: 12; border: round $primary; }
    .box { border: round $surface; padding: 1; margin: 0 0 1 0; }
    .row { height: auto; }
    .row > * { margin-right: 1; }
    .grow { width: 1fr; }
    ProgressBar { margin: 0 0 1 0; }
    DataTable { height: 10; }
    #flash_actions Button, #part_actions Button, #sideload_actions Button, #payload_actions Button, #tools_actions Button { margin-right: 1; }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "refresh_device", "Refresh device"),
    ]

    def __init__(self):
        super().__init__()
        self.device = DeviceState()
        self._cancel = threading.Event()
        self._busy = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("Device: disconnected", id="status")
        with TabbedContent(id="main"):
            with TabPane("Flash", id="tab-flash"):
                with VerticalScroll():
                    with Vertical(classes="box"):
                        yield Label("ROM source (.zip, payload.bin, or extracted folder)")
                        with Horizontal(classes="row"):
                            yield Input(placeholder="/path/to/rom.zip or payload.bin or folder", id="flash_source", classes="grow")
                        with Horizontal(classes="row"):
                            yield Select([("Slot A", "a"), ("Slot B", "b"), ("Both (A/B)", "ab")], value="a", id="flash_slot")
                            yield Select([("Reboot system", "system"), ("Reboot bootloader", "bootloader"), ("Stay", "stay")], value="system", id="flash_reboot")
                        with Horizontal(classes="row"):
                            yield Checkbox("Wipe data", id="flash_wipe")
                            yield Checkbox("Disable verity", id="flash_verity")
                        with Horizontal(classes="row"):
                            yield Input(placeholder="Custom kernel (AnyKernel3 ZIP or Image, optional)", id="flash_kernel", classes="grow")
                        with Horizontal(classes="row", id="flash_actions"):
                            yield Button("Plan", id="flash_plan", variant="primary")
                            yield Button("Start Flash", id="flash_start", variant="success")
                            yield Button("Cancel", id="flash_cancel", variant="error")
                        yield ProgressBar(total=100, id="flash_progress")
                        yield Static("", id="flash_status")
                    with Vertical(classes="box"):
                        yield Label("Plan")
                        yield Log(id="flash_plan_log")

            with TabPane("Partition", id="tab-partition"):
                with VerticalScroll():
                    with Vertical(classes="box"):
                        yield Label("Flash single partition image")
                        with Horizontal(classes="row"):
                            yield Input(placeholder="Partition (e.g. boot, init_boot, vbmeta)", id="part_name")
                            yield Input(placeholder="/path/to/image.img", id="part_file", classes="grow")
                        with Horizontal(classes="row"):
                            yield Checkbox("Disable verity (vbmeta)", id="part_verity")
                        with Horizontal(classes="row", id="part_actions"):
                            yield Button("Flash Partition", id="part_flash", variant="primary")
                            yield Button("Cancel", id="part_cancel", variant="error")
                        yield ProgressBar(total=100, id="part_progress")
                        yield Static("", id="part_status")

            with TabPane("Sideload", id="tab-sideload"):
                with VerticalScroll():
                    with Vertical(classes="box"):
                        yield Label("ADB sideload ZIP")
                        with Horizontal(classes="row"):
                            yield Input(placeholder="/path/to/update.zip", id="sideload_zip", classes="grow")
                        with Horizontal(classes="row", id="sideload_actions"):
                            yield Button("Sideload", id="sideload_start", variant="primary")
                            yield Button("Cancel", id="sideload_cancel", variant="error")
                        yield ProgressBar(total=100, id="sideload_progress")
                        yield Static("", id="sideload_status")

            with TabPane("Payload", id="tab-payload"):
                with VerticalScroll():
                    with Vertical(classes="box"):
                        yield Label("Payload / ROM archive")
                        with Horizontal(classes="row"):
                            yield Input(placeholder="/path/to/payload.bin or rom.zip", id="payload_archive", classes="grow")
                        with Horizontal(classes="row"):
                            yield Input(placeholder="Output dir", value="extracted", id="payload_out", classes="grow")
                            yield Input(placeholder="Partitions (space/comma separated, empty=all)", id="payload_parts", classes="grow")
                        with Horizontal(classes="row", id="payload_actions"):
                            yield Button("Inspect", id="payload_inspect", variant="primary")
                            yield Button("Extract", id="payload_extract", variant="success")
                            yield Button("Cancel", id="payload_cancel", variant="error")
                        yield ProgressBar(total=100, id="payload_progress")
                        yield Static("", id="payload_status")
                        yield DataTable(id="payload_table")

            with TabPane("Tools", id="tab-tools"):
                with VerticalScroll():
                    with Vertical(classes="box"):
                        yield Label("Reboot / slot / fastboot commands")
                        with Horizontal(classes="row"):
                            yield Button("Reboot System", id="tool_reboot_system")
                            yield Button("Reboot Bootloader", id="tool_reboot_bootloader")
                            yield Button("Reboot FastbootD", id="tool_reboot_fastbootd")
                            yield Button("Reboot Recovery", id="tool_reboot_recovery")
                        with Horizontal(classes="row"):
                            yield Button("Set Slot A", id="tool_slot_a")
                            yield Button("Set Slot B", id="tool_slot_b")
                        with Horizontal(classes="row"):
                            yield Input(placeholder="fastboot arg1 arg2 ...", id="tool_fastboot_cmd", classes="grow")
                            yield Button("Run Fastboot", id="tool_run_fastboot", variant="primary")
                        with Horizontal(classes="row"):
                            yield Input(placeholder="adb arg1 arg2 ...", id="tool_adb_cmd", classes="grow")
                            yield Button("Run ADB", id="tool_run_adb", variant="primary")
                        yield Static("", id="tools_status")

        yield Log(id="log")
        yield Footer()

    def on_mount(self):
        table = self.query_one("#payload_table", DataTable)
        table.add_columns("Origin", "Name", "File", "Size")
        self.set_interval(2.0, self.refresh_device)
        self.refresh_device()

    def write_log(self, msg: str):
        self.query_one("#log", Log).write_line(msg)

    def _set_busy(self, busy: bool):
        self._busy = busy
        if not busy:
            self._cancel.clear()

    def _check_busy(self) -> bool:
        if self._busy:
            self.write_log("Another operation is running")
            return True
        return False

    def action_refresh_device(self):
        self.refresh_device()

    @work(thread=True, exclusive=True, group="device")
    def refresh_device(self):
        try:
            mode, info = detect_connected_device()
            self.call_from_thread(self._update_device, mode, info)
        except Exception as e:
            self.call_from_thread(self.write_log, f"Device detect error: {e}")

    def _update_device(self, mode, info):
        self.device = DeviceState(mode=mode, info=info)
        if mode == DeviceMode.DISCONNECTED or info is None:
            text = "Device: disconnected"
        else:
            slot = f" slot={info.current_slot}" if getattr(info, "current_slot", "") else ""
            text = f"Device: {mode.value} | {getattr(info, 'product', 'Unknown')}{slot}"
        self.query_one("#status", Static).update(text)

    def _run_tool(self, tool: str, args: list[str]):
        if self._check_busy():
            return
        self._set_busy(True)
        self._cancel.clear()
        self.run_tool_worker(tool, args)

    @work(thread=True, exclusive=True, group="op")
    def run_tool_worker(self, tool: str, args: list[str]):
        try:
            self.call_from_thread(self.write_log, f"$ {tool} {' '.join(args)}")
            rc, out = run_tool(tool, args, timeout=180.0, cancel_flag=self._cancel.is_set)
            if out:
                for line in out.splitlines():
                    self.call_from_thread(self.write_log, line)
            self.call_from_thread(self.write_log, f"{tool} exited with {rc}")
        except Exception as e:
            self.call_from_thread(self.write_log, f"Error: {e}")
        finally:
            self.call_from_thread(self._set_busy, False)

    @on(Button.Pressed, "#tool_reboot_system")
    def _reboot_system(self):
        self._run_tool("fastboot", ["reboot"])

    @on(Button.Pressed, "#tool_reboot_bootloader")
    def _reboot_bootloader(self):
        self._run_tool("fastboot", ["reboot", "bootloader"])

    @on(Button.Pressed, "#tool_reboot_fastbootd")
    def _reboot_fastbootd(self):
        self._run_tool("fastboot", ["reboot", "fastboot"])

    @on(Button.Pressed, "#tool_reboot_recovery")
    def _reboot_recovery(self):
        self._run_tool("fastboot", ["reboot", "recovery"])

    @on(Button.Pressed, "#tool_slot_a")
    def _slot_a(self):
        self._run_tool("fastboot", ["set_active", "a"])

    @on(Button.Pressed, "#tool_slot_b")
    def _slot_b(self):
        self._run_tool("fastboot", ["set_active", "b"])

    @on(Button.Pressed, "#tool_run_fastboot")
    def _run_fastboot(self):
        cmd = self.query_one("#tool_fastboot_cmd", Input).value.strip()
        if cmd:
            self._run_tool("fastboot", cmd.split())

    @on(Button.Pressed, "#tool_run_adb")
    def _run_adb(self):
        cmd = self.query_one("#tool_adb_cmd", Input).value.strip()
        if cmd:
            self._run_tool("adb", cmd.split())

    @on(Button.Pressed, "#flash_cancel")
    @on(Button.Pressed, "#part_cancel")
    @on(Button.Pressed, "#sideload_cancel")
    @on(Button.Pressed, "#payload_cancel")
    def _cancel_op(self):
        self._cancel.set()
        self.write_log("Cancel requested")

    @on(Button.Pressed, "#flash_plan")
    def _flash_plan(self):
        if self._check_busy():
            return
        source = self.query_one("#flash_source", Input).value.strip()
        kernel = self.query_one("#flash_kernel", Input).value.strip()
        if not source:
            self.write_log("Flash source is required")
            return
        self._set_busy(True)
        self._cancel.clear()
        self.do_flash_plan(source, kernel)

    @work(thread=True, exclusive=True, group="op")
    def do_flash_plan(self, source: str, kernel_source: str = ""):
        try:
            opts = self._flash_opts()
            items = self._load_rom_items(source)
            if kernel_source:
                self._apply_kernel_override(opts, items, os.path.abspath(kernel_source))
            item_map = merge_rom_items_with_overrides(items, opts)
            ctx = self._plan_ctx(item_map)
            _, planned = plan_rom_flash_steps(item_map, opts, legacy_non_dynamic=ctx["legacy_non_dynamic"], is_ab=ctx["is_ab"], slotted_override=ctx["slotted_override"] or None)
            lines = [f"Planned {len(planned)} step(s)"]
            for part, item, need_fd, wipe_super in planned:
                mode = "wipe-super" if wipe_super else ("fastbootd" if need_fd else "bootloader")
                lines.append(f"{part} [{mode}] {item.size_bytes} bytes  {os.path.basename(item.file_path)}")
            self.call_from_thread(self._set_plan_log, lines)
        except Exception as e:
            self.call_from_thread(self.write_log, f"Plan error: {e}")
        finally:
            self.call_from_thread(self._set_busy, False)

    def _set_plan_log(self, lines):
        log = self.query_one("#flash_plan_log", Log)
        log.clear()
        for l in lines:
            log.write_line(l)

    def _flash_opts(self) -> FlashPlanOptions:
        return FlashPlanOptions(
            slot_mode=str(self.query_one("#flash_slot", Select).value or "a"),
            reboot_after=str(self.query_one("#flash_reboot", Select).value or "system"),
            wipe_data=bool(self.query_one("#flash_wipe", Checkbox).value),
            disable_verity=bool(self.query_one("#flash_verity", Checkbox).value),
        )

    def _apply_kernel_override(self, opts: FlashPlanOptions, rom_items, kernel_source: str):
        from kernel_patch import patch_boot_with_kernel, find_magiskboot

        target_stem = "boot"
        boot_item = next((it for it in rom_items if it.stem == target_stem), None)
        if boot_item is None:
            raise FileNotFoundError(f"Could not find {target_stem}.img in ROM to patch kernel")
        mb = find_magiskboot()
        if not mb:
            raise FileNotFoundError("magiskboot not found in PATH; required for custom kernel patching")
        out_dir = os.path.join(os.path.expanduser("~"), "Downloads", "LeafFlasher", "patched")
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, f"{target_stem}.kernel-patched.img")
        self.call_from_thread(self.write_log, f"Patching {target_stem}.img with custom kernel...")
        patched = patch_boot_with_kernel(
            boot_item.file_path,
            kernel_source,
            output_path=out_path,
            magiskboot_path=mb,
            log_cb=lambda m: self.call_from_thread(self.write_log, str(m)),
        )
        opts.extra_files = [x for x in opts.extra_files if x.target_stem != target_stem]
        opts.extra_files.append(ExtraOverride(patched, target_stem))
        self.call_from_thread(self.write_log, f"Kernel patched into {target_stem}.img -> {patched}")

    def _load_rom_items(self, source: str):
        src = os.path.abspath(source)
        if os.path.isdir(src):
            self.call_from_thread(self.write_log, f"Indexing folder: {src}")
            return index_rom_folder(src)
        if not os.path.isfile(src):
            raise FileNotFoundError(src)
        low = src.lower()
        if low.endswith(".zip") or low.endswith(".bin"):
            out_dir = os.path.join(os.path.expanduser("~"), "Downloads", "LeafFlasher", "unpacked_" + os.path.splitext(os.path.basename(src))[0][:40])
            self.call_from_thread(self.write_log, f"Extracting {src} -> {out_dir}")

            def prog(done, total, speed, label):
                if self._cancel.is_set():
                    raise InterruptedError("Cancelled")
                pct = int((done * 100) / max(1, total))
                self.call_from_thread(self._set_progress, "#flash_progress", "#flash_status", pct, f"Extract {label} {pct}%")

            extract_full_rom_zip(src, out_dir, progress_cb=prog, cancel_flag=self._cancel.is_set)
            return index_rom_folder(out_dir)
        raise ValueError("Source must be .zip, .bin, or folder")

    def _plan_ctx(self, item_map):
        mode, info = detect_connected_device()
        vmap = fastboot_getvars() if mode.is_fastboot else {}
        is_ab = bool(info and info.current_slot) or (str(vmap.get("slot-count", "")).strip().isdigit() and int(vmap.get("slot-count", "0")) >= 2)
        fastbootd_items = [i for i in item_map.values() if i.flash_in_fastbootd]
        is_userspace_raw = vmap.get("is-userspace", "").lower()
        super_name = vmap.get("super-partition-name", "")
        has_dlkm_or_ext = any(i.stem.endswith("_dlkm") or i.stem in ("product", "system_ext", "odm", "super", "super_empty", "mi_ext") for i in fastbootd_items)
        has_dynamic = (is_userspace_raw in ("yes", "no")) or bool(super_name) or has_dlkm_or_ext
        legacy_non_dynamic = (not has_dynamic and bool(fastbootd_items) and not (info and info.is_userspace))
        slotted_override = {}
        if is_ab:
            for it in item_map.values():
                if it.stem not in {"userdata", "metadata", "cache", "super", "super_empty", "persist", "cust", "splash", "misc", "frp"} and not it.flash_in_fastbootd:
                    hs = vmap.get(f"has-slot:{it.stem}", "").lower()
                    if hs in ("yes", "no"):
                        slotted_override[it.stem] = (hs == "yes")
        return {"mode": mode, "info": info, "is_ab": is_ab, "legacy_non_dynamic": legacy_non_dynamic, "slotted_override": slotted_override}

    def _set_progress(self, bar_id: str, status_id: str, pct: int, text: str):
        self.query_one(bar_id, ProgressBar).update(progress=max(0, min(100, pct)))
        self.query_one(status_id, Static).update(text)

    @on(Button.Pressed, "#flash_start")
    def _flash_start(self):
        if self._check_busy():
            return
        source = self.query_one("#flash_source", Input).value.strip()
        kernel = self.query_one("#flash_kernel", Input).value.strip()
        if not source:
            self.write_log("Flash source is required")
            return
        self._set_busy(True)
        self._cancel.clear()
        self.do_flash(source, kernel)

    @work(thread=True, exclusive=True, group="op")
    def do_flash(self, source: str, kernel_source: str = ""):
        try:
            opts = self._flash_opts()
            items = self._load_rom_items(source)
            if kernel_source:
                self._apply_kernel_override(opts, items, os.path.abspath(kernel_source))
            self.call_from_thread(self.write_log, f"Flashing {len(items)} image(s)")

            def log_cb(msg):
                self.call_from_thread(self.write_log, str(msg))

            def progress_cb(idx, total, label, done, tot):
                pct = int(((idx + (done / max(1, tot))) / max(1, total)) * 100)
                text = f"[{idx+1}/{total}] {label} {int((done*100)/max(1,tot))}%"
                self.call_from_thread(self._set_progress, "#flash_progress", "#flash_status", pct, text)

            execute_rom_flash(
                items,
                opts,
                log_cb=log_cb,
                progress_cb=progress_cb,
                pause_flag=lambda: False,
                cancel_flag=self._cancel.is_set,
                proc_holder=[None],
                status_cb=lambda m, i: self.call_from_thread(self.write_log, f"Device: {m.value}"),
            )
            self.call_from_thread(self._set_progress, "#flash_progress", "#flash_status", 100, "Flash complete")
            self.call_from_thread(self.write_log, "Flash completed")
        except Exception as e:
            self.call_from_thread(self.write_log, f"Flash error: {e}")
            self.call_from_thread(self._set_progress, "#flash_progress", "#flash_status", 0, f"Error: {e}")
        finally:
            self.call_from_thread(self._set_busy, False)

    @on(Button.Pressed, "#part_flash")
    def _part_flash(self):
        if self._check_busy():
            return
        part = self.query_one("#part_name", Input).value.strip()
        img = self.query_one("#part_file", Input).value.strip()
        if not part or not img:
            self.write_log("Partition name and image path are required")
            return
        self._set_busy(True)
        self._cancel.clear()
        self.do_part_flash(part, img, bool(self.query_one("#part_verity", Checkbox).value))

    @work(thread=True, exclusive=True, group="op")
    def do_part_flash(self, part: str, img: str, disable_verity: bool):
        try:
            def prog(done, total):
                pct = int((done * 100) / max(1, total))
                self.call_from_thread(self._set_progress, "#part_progress", "#part_status", pct, f"{part} {pct}%")

            ok, msg = fastboot_flash_file(part, os.path.abspath(img), disable_verity=disable_verity, log_cb=lambda m: self.call_from_thread(self.write_log, str(m)), progress_cb=prog, proc_holder=[None], cancel_flag=self._cancel.is_set)
            self.call_from_thread(self.write_log, f"{part}: {msg}")
            self.call_from_thread(self._set_progress, "#part_progress", "#part_status", 100 if ok else 0, msg)
        except Exception as e:
            self.call_from_thread(self.write_log, f"Partition flash error: {e}")
        finally:
            self.call_from_thread(self._set_busy, False)

    @on(Button.Pressed, "#sideload_start")
    def _sideload_start(self):
        if self._check_busy():
            return
        zip_path = self.query_one("#sideload_zip", Input).value.strip()
        if not zip_path:
            self.write_log("ZIP path is required")
            return
        self._set_busy(True)
        self._cancel.clear()
        self.do_sideload(zip_path)

    @work(thread=True, exclusive=True, group="op")
    def do_sideload(self, zip_path: str):
        try:
            def prog(done, total):
                pct = int((done * 100) / max(1, total))
                self.call_from_thread(self._set_progress, "#sideload_progress", "#sideload_status", pct, f"Sideload {pct}%")

            ok, msg = adb_sideload_zip(os.path.abspath(zip_path), progress_cb=prog, log_cb=lambda m: self.call_from_thread(self.write_log, str(m)), proc_holder=[None], cancel_flag=self._cancel.is_set)
            self.call_from_thread(self.write_log, msg)
            self.call_from_thread(self._set_progress, "#sideload_progress", "#sideload_status", 100 if ok else 0, msg)
        except Exception as e:
            self.call_from_thread(self.write_log, f"Sideload error: {e}")
        finally:
            self.call_from_thread(self._set_busy, False)

    @on(Button.Pressed, "#payload_inspect")
    def _payload_inspect(self):
        if self._check_busy():
            return
        archive = self.query_one("#payload_archive", Input).value.strip()
        if not archive:
            self.write_log("Archive path is required")
            return
        self._set_busy(True)
        self._cancel.clear()
        self.do_payload_inspect(archive)

    @work(thread=True, exclusive=True, group="op")
    def do_payload_inspect(self, archive: str):
        try:
            entries = inspect_rom_archive(os.path.abspath(archive))
            self.call_from_thread(self._fill_payload_table, entries)
            self.call_from_thread(self.write_log, f"Found {len(entries)} entries")
        except Exception as e:
            self.call_from_thread(self.write_log, f"Inspect error: {e}")
        finally:
            self.call_from_thread(self._set_busy, False)

    def _fill_payload_table(self, entries):
        table = self.query_one("#payload_table", DataTable)
        table.clear()
        for e in entries:
            table.add_row(e.origin, e.name, e.output_file_name, str(e.size_bytes))

    @on(Button.Pressed, "#payload_extract")
    def _payload_extract(self):
        if self._check_busy():
            return
        archive = self.query_one("#payload_archive", Input).value.strip()
        out_dir = self.query_one("#payload_out", Input).value.strip() or "extracted"
        parts_raw = self.query_one("#payload_parts", Input).value.strip()
        if not archive:
            self.write_log("Archive path is required")
            return
        parts = [p.strip() for p in parts_raw.replace(",", " ").split() if p.strip()]
        self._set_busy(True)
        self._cancel.clear()
        self.do_payload_extract(archive, out_dir, parts)

    @work(thread=True, exclusive=True, group="op")
    def do_payload_extract(self, archive: str, out_dir: str, parts: list[str]):
        try:
            archive = os.path.abspath(archive)
            out_dir = os.path.abspath(out_dir)
            entries = inspect_rom_archive(archive)
            if parts:
                wanted = {p.lower() for p in parts}
                selected = [e for e in entries if e.name.lower() in wanted or e.output_file_name.lower() in wanted]
            else:
                selected = [e for e in entries if e.origin == "PAYLOAD_BIN"] or entries

            def prog(done, total, speed, label):
                if self._cancel.is_set():
                    raise InterruptedError("Cancelled")
                pct = int((done * 100) / max(1, total))
                self.call_from_thread(self._set_progress, "#payload_progress", "#payload_status", pct, f"{label} {pct}%")

            if parts:
                out = extract_selected_partitions(archive, selected, out_dir, progress_cb=prog, cancel_flag=self._cancel.is_set)
            else:
                out = extract_full_rom_zip(archive, out_dir, progress_cb=prog, cancel_flag=self._cancel.is_set)
            self.call_from_thread(self.write_log, f"Extracted {len(out)} file(s) to {out_dir}")
            self.call_from_thread(self._set_progress, "#payload_progress", "#payload_status", 100, f"Extracted {len(out)} file(s)")
        except Exception as e:
            self.call_from_thread(self.write_log, f"Extract error: {e}")
            self.call_from_thread(self._set_progress, "#payload_progress", "#payload_status", 0, f"Error: {e}")
        finally:
            self.call_from_thread(self._set_busy, False)


def main():
    LeafFlasherTUI().run()


if __name__ == "__main__":
    main()
