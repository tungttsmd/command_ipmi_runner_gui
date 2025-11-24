import tkinter as tk
from tkinter import ttk, messagebox
import subprocess
import threading
import json
import os
from datetime import datetime
import time


# =====================================================================
#                         IPMI RUNNER (LOGIC)
# =====================================================================
def run_ipmi(ip, command, app_ref=None):
    """Chạy ipmitool và stream output (có hỗ trợ STOP và timeout)."""
    
    # Lấy timeout từ cấu hình
    timeout_sec = getattr(app_ref, 'command_timeout', 2)  # Mặc định 2 giây nếu không có cấu hình
    cmd = f"ipmitool -I lanplus -H {ip} -U admin -P admin chassis power {command}"

    process = subprocess.Popen(
        cmd,
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,  # Line buffered
        universal_newlines=True
    )

    # Gán process để có thể dừng nếu cần
    if app_ref is not None:
        app_ref.current_process = process

    # Đọc output với timeout
    start_time = time.time()
    output = []
    while True:
        # Kiểm tra timeout
        if time.time() - start_time > timeout_sec:
            process.terminate()  # Gửi tín hiệu dừng
            yield f"Lỗi: Quá thời gian chờ ({timeout_sec} giây)"
            return

        # Đọc dòng output
        line = process.stdout.readline()
        if not line and process.poll() is not None:
            break  # Kết thúc nếu process đã xong

        if line:
            line = line.strip()
            if "ipmitool" in line and "is not recognized" in line:
                continue
            output.append(line)
            yield line

    # Trả về output nếu cần
    process.wait()
    return process.returncode

# =====================================================================
#                     MAIN APP (GIAO DIỆN)
# =====================================================================
class IPMIApp:
    def __init__(self, root):
        self.root = root

        # DEFAULT FILE
        self.device_file = "host.list.json"
        self.settings_file = "settings.json"
        
        # ALL UPDATE DEFAULT
        self.auto_update_enabled = False
        self.auto_update_interval = 60
        self.device_rowid = {}    # map device → treeview row_id

        # Dropdown
        self.filter_group_var = tk.StringVar(value="Tất cả")
        self.filter_status_var = tk.StringVar(value="Tất cả")


        # Auto update input
        self.auto_update_var = tk.StringVar(value="60")   # <----- THÊM DÒNG NÀY

        # DEFAULT STOP
        self.current_process = None
        self.stop_flag = False
        self.command_timeout = 2  # Default timeout in seconds

        # ------------------------------------
        # LOAD SETTINGS (KHÔNG ĐƯỢC GHI ĐÈ LẠI)
        # ------------------------------------
        if os.path.exists(self.settings_file):
            try:
                with open(self.settings_file, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    if "device_file" in cfg:
                        self.device_file = cfg["device_file"]
                    if "command_timeout" in cfg:
                        self.command_timeout = int(cfg["command_timeout"])
            except:
                # nếu settings hỏng → dùng default
                pass

        print(">> Using device file:", self.device_file)

        self.root.title("IPMI Controller")
        self.root.geometry("1200x750")
        self.root.minsize(1000, 650)

        # ------------------------------------
        # LOAD DEVICE LIST (KHÔNG override!)
        # ------------------------------------
        self.devices = self.load_devices()
        self.device_status = {dev: "?" for dev in self.devices}
        self.device_updated = {dev: "" for dev in self.devices}

        # Tạo giao diện
        self.create_layout()

        # Thực đơn chuột phải
        self.right_menu = tk.Menu(self.root, tearoff=0)
        self.right_menu.add_command(label="Bật máy", command=lambda: self.menu_action("on"))
        self.right_menu.add_command(label="Tắt máy", command=lambda: self.menu_action("off"))
        self.right_menu.add_command(label="Khởi động lại", command=lambda: self.menu_action("reset"))
        self.right_menu.add_command(label="Trạng thái", command=lambda: self.menu_action("status"))
        
        # Biến lưu trữ lần click cuối cùng cho Shift+Click
        self.last_clicked = None

    # =====================================================================
    #                          LOAD DEVICE LIST
    # =====================================================================
    def load_devices(self):
        try:
            if not os.path.exists(self.device_file):
                messagebox.showerror(
                    "Lỗi",
                    f"Không tìm thấy file danh sách thiết bị:\n\n{self.device_file}"
                )
                return {}

            with open(self.device_file, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Kiểm tra định dạng JSON phải là object
            if not isinstance(data, dict):
                messagebox.showwarning(
                    "Lỗi JSON",
                    "File JSON không phải dạng object hợp lệ.\n\n"
                    "Ví dụ đúng:\n"
                    "{\n"
                    '    "101": "192.168.1.10",\n'
                    '    "201": "192.168.1.20"\n'
                    "}"
                    "\n\n"
                    "Vui lòng kiểm tra lại file JSON hoặc thay đổi file path trong tab Settings"
                )
                return {}

            # Chỉ lấy những key là số
            valid = {k: v for k, v in data.items() if str(k).isdigit()}
            invalid = [k for k in data if not str(k).isdigit()]

            if invalid:
                example_json = """\
                    Ví dụ file JSON hợp lệ:

                    {
                        "101": "192.168.1.10",
                        "102": "192.168.1.11",
                        "103": "192.168.6.50"
                    }
                    """

                messagebox.showwarning(
                    "Cảnh báo",
                    "JSON chứa nội dung sai định dạng:\n\n"
                    + example_json
                    + "\n\nVui lòng kiểm tra lại nội dung file."
                )

            return valid

        except json.JSONDecodeError:
            messagebox.showerror(
                "Lỗi JSON",
                f"File '{self.device_file}' không phải là file JSON hợp lệ.\n"
                "Vui lòng kiểm tra lại nội dung file."
            )
            return {}

        except Exception as e:
            messagebox.showerror(
                "Lỗi",
                f"Không thể đọc file thiết bị:\n{self.device_file}\n\n{e}"
            )
            return {}

    # =====================================================================
    #                           CREATE GUI
    # =====================================================================
    def create_layout(self):
        # Notebook (tab control)
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True)

        # Tab MAIN
        self.main_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.main_tab, text="Dashboard")

        # Tab SETTINGS
        self.settings_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.settings_tab, text="Settings")

        # Build interface in tabs
        self.build_main_tab(self.main_tab)
        self.build_settings_tab(self.settings_tab)

    def build_main_tab(self, parent):
        # ====== MASTER FRAME (2 COLUMN LAYOUT) ======
        master = ttk.Frame(parent)
        master.pack(fill="both", expand=True)

        # LEFT (90%)
        left = ttk.Frame(master)
        left.pack(side="left", fill="both", expand=True, padx=5, pady=5)

        # RIGHT SIDEBAR (chiều rộng cố định)
        right = ttk.Frame(master, width=260)
        right.pack(side="right", fill="y", padx=5, pady=5)
        right.pack_propagate(False)  # quan trọng: KHÔNG cho auto-resize

        # ====== LEFT CONTENT ======
        self.create_quick_box(left)
        self.create_search_box(left)
        self.create_device_list(left)
        self.create_output_box(left)

        # ====== RIGHT SIDEBAR ======
        self.build_sidebar(right)

    def build_sidebar(self, parent):
        box = ttk.LabelFrame(parent, text="Bộ lọc & điều khiển", padding=10)
        box.pack(fill="both", expand=True)

        ttk.Label(box, text="Lọc nhóm:").pack(anchor="w")
        ttk.OptionMenu(box, self.filter_group_var, "Tất cả",
                    *self.build_group_options(),
                    command=lambda _: self.apply_filters()).pack(fill="x", pady=3)

        ttk.Label(box, text="Trạng thái:").pack(anchor="w")
        ttk.OptionMenu(box, self.filter_status_var, "Tất cả",
                    "Tất cả", "ON", "OFF", "MẤT KẾT NỐI",
                    command=lambda _: self.apply_filters()).pack(fill="x", pady=3)

        # ======== THÊM SEPARATOR ========
        ttk.Separator(box, orient="horizontal").pack(fill="x", pady=8)
        # =================================

        ttk.Button(box, text="Xóa bộ lọc", command=self.clear_filters).pack(fill="x", pady=5)

        # Thêm separator nữa
        ttk.Separator(box, orient="horizontal").pack(fill="x", pady=8)

        ttk.Button(box, text="Cập nhật trạng thái", command=self.update_all_status).pack(fill="x", pady=5)
        
        # Thêm separator nữa
        ttk.Separator(box, orient="horizontal").pack(fill="x", pady=8)

        ttk.Label(box, text="Auto update (giây):").pack(anchor="w")
        ttk.Entry(box, textvariable=self.auto_update_var).pack(fill="x", pady=3)

        ttk.Button(box, text="Bật Auto Update", command=self.enable_auto_update).pack(fill="x", pady=5)
        ttk.Button(box, text="Tắt", command=self.disable_auto_update).pack(fill="x", pady=5)

        # separator cuối
        ttk.Separator(box, orient="horizontal").pack(fill="x", pady=8)

        ttk.Button(box, text="Xoá lịch sử", command=self.clear_output).pack(fill="x", pady=5)
        ttk.Button(box, text="Dừng lệnh", command=self.stop_current_command).pack(fill="x", pady=5)

    def clear_filters(self):
        """Reset toàn bộ filter về mặc định."""
        self.filter_group_var.set("Tất cả")
        self.filter_status_var.set("Tất cả")
        self.search_var.set("")
        self.refresh_device_table()

    def build_settings_tab(self, parent):
        frame = ttk.LabelFrame(parent, text="Cấu hình nguồn dữ liệu", padding=10)
        frame.pack(fill="x", padx=20, pady=20)

        # File danh sách thiết bị
        ttk.Label(frame, text="File danh sách thiết bị (JSON):").pack(anchor="w")

        self.device_path_var = tk.StringVar()
        self.device_path_var.set(self.device_file)

        entry_frame = ttk.Frame(frame)
        entry_frame.pack(fill="x", pady=5)
        
        entry = ttk.Entry(entry_frame, textvariable=self.device_path_var, width=60)
        entry.pack(side="left", padx=5)

        ttk.Button(entry_frame, text="Browse...", command=self.pick_device_file).pack(side="left")
        
        # Timeout setting
        timeout_frame = ttk.Frame(frame)
        timeout_frame.pack(fill="x", pady=10)
        
        ttk.Label(timeout_frame, text="Thời gian chờ lệnh (giây):").pack(side="left")
        
        self.timeout_var = tk.StringVar(value=str(self.command_timeout))
        ttk.Entry(timeout_frame, textvariable=self.timeout_var, width=5).pack(side="left", padx=5)

        # Save button
        ttk.Button(frame, text="Lưu cài đặt", command=self.save_settings).pack(pady=10)
    
    def pick_device_file(self):
        from tkinter import filedialog
        file_path = filedialog.askopenfilename(
            title="Chọn file JSON",
            filetypes=[("JSON Files", "*.json")]
        )
        if file_path:
            self.device_path_var.set(file_path)

    def save_settings(self):
        new_path = self.device_path_var.get().strip()

        if not os.path.exists(new_path):
            messagebox.showerror("Lỗi", "File không tồn tại!")
            return
            
        # Cập nhật timeout nếu có thay đổi
        try:
            timeout = int(self.timeout_var.get())
            if timeout < 1:
                raise ValueError("Thời gian chờ phải lớn hơn 0")
            self.command_timeout = timeout
        except ValueError as e:
            messagebox.showerror("Lỗi", f"Thời gian chờ không hợp lệ: {e}")
            return

        # Ghi file settings.json
        with open("settings.json", "w", encoding="utf-8") as f:
            json.dump({
                "device_file": new_path,
                "command_timeout": self.command_timeout
            }, f, indent=4)

        # Popup yêu cầu restart
        if messagebox.askyesno("Khởi động lại", 
                            "Cần khởi động lại ứng dụng để áp dụng thay đổi.\nBạn có muốn restart ngay bây giờ không?"):
            self.restart_program()
        
    def restart_program(self):
        import sys
        os.execv(sys.executable, ['python'] + sys.argv)

    # =====================================================================
    #                           QUICK CONTROL
    # =====================================================================
    def create_quick_box(self, parent):
        frame = ttk.LabelFrame(parent, text="Điều khiển nhanh", padding=5)
        frame.pack(fill="x", pady=5)

        ttk.Label(frame, text="ID:").pack(side="left")

        self.quick_var = tk.StringVar()
        ent = ttk.Entry(frame, textvariable=self.quick_var, width=8)
        ent.pack(side="left", padx=5)

        # Theo dõi mỗi lần gõ để bật/tắt nút
        ent.bind("<KeyRelease>", lambda e: self.update_quick_buttons())

        # Lưu danh sách nút để enable/disable
        self.quick_buttons = []

        def make_btn(cmd, label):
            btn = ttk.Button(frame, text=label, width=5,
                            command=lambda c=cmd: self.run_quick(c))
            btn.pack(side="left", padx=3)
            self.quick_buttons.append(btn)

        make_btn("on", "Bật")
        make_btn("off", "Tắt")
        make_btn("reset", "RST")
        make_btn("status", "STT")

        # Ban đầu disable hết
        self.update_quick_buttons()

    def update_quick_buttons(self):
        dev = self.quick_var.get().strip()

        valid = dev.isdigit() and dev in self.devices

        for btn in self.quick_buttons:
            if valid:
                btn.state(["!disabled"])  # enable
            else:
                btn.state(["disabled"])   # disable

    def run_quick(self, cmd):
        dev = self.quick_var.get().strip()
        if not dev or dev not in self.devices:
            return
        threading.Thread(target=self.run_direct, args=(dev, cmd), daemon=True).start()

    def run_direct(self, dev, cmd):
        ip = self.devices[dev]
        # Add timestamped separator before command
        timestamp = datetime.now().strftime("%H:%M")
        self.log(f"\n{'='*20} {timestamp} {'='*60}")

        try:
            self.stop_flag = False  # reset stop flag
            for line in run_ipmi(ip, cmd, self):
                self.log(line)

            # Map command to Vietnamese action
            cmd_names = {
                "on": "Bật máy",
                "off": "Tắt máy",
                "reset": "Khởi động lại",
                "status": "Kiểm tra trạng thái"
            }
            action = cmd_names.get(cmd, f"lệnh {cmd}")
            self.log(f"→ {dev}\n")
            self.update_status_after_action(dev, ip)

        except Exception as e:
            self.log(f"Lỗi: {e}")

    # =====================================================================
    #                           UPDATE ALL STATUS
    # =====================================================================
    def update_all_status(self):
        devs = list(self.devices.keys())
        self.log(f"||| Bắt đầu cập nhật trạng thái {len(devs)} thiết bị (x20)… |||\n\n")

        # 1) TOÀN BỘ → ĐANG KIỂM TRA...
        for dev in devs:
            self.device_status[dev] = "Đang kiểm tra…"
            self.device_updated[dev] = ""

        self.refresh_device_table()    # refresh 1 lần duy nhất

        temp_status = {dev: None for dev in devs}

        # ================= WORKER =================
        def worker(dev_list):
            for dev in dev_list:
                ip = self.devices[dev]
                result = "MẤT KẾT NỐI"

                try:
                    for line in run_ipmi(ip, "status"):
                        l = line.lower()

                        if "chassis power is on" in l or " on" in l:
                            result = "ON"
                        elif "chassis power is off" in l or " off" in l:
                            result = "OFF"
                        elif "error" in l or "fail" in l:
                            result = "MẤT KẾT NỐI"

                except:
                    result = "MẤT KẾT NỐI"

                temp_status[dev] = result

        # ================= CHIA 20 THREAD =================
        chunk = max(1, len(devs) // 20)
        chunks = [devs[i:i+chunk] for i in range(0, len(devs), chunk)]
        threads = []

        for c in chunks:
            t = threading.Thread(target=worker, args=(c,), daemon=True)
            t.start()
            threads.append(t)

        # ================= FINALIZE =================
        def finalize():
            for t in threads:
                t.join()

            for dev in devs:
                self.device_status[dev] = temp_status.get(dev, "MẤT KẾT NỐI")
                self.device_updated[dev] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            self.refresh_device_table()   # reload 1 lần sau cùng
            self.log("✔ Hoàn tất cập nhật toàn bộ.")

        threading.Thread(target=finalize, daemon=True).start()

        # TẠO 20 THREAD
        for c in chunks:
            t = threading.Thread(target=worker, args=(c,), daemon=True)
            t.start()
            threads.append(t)

        self.log("||| Đã chạy toàn bộ thread |||\n\n")

    def update_status_after_action(self, dev, ip):
        def worker():
            import time
            for _ in range(4):
                status = "MẤT KẾT NỐI"

                try:
                    for line in run_ipmi(ip, "status"):
                        l = line.lower()
                        if "on" in l:
                            status = "ON"
                        elif "off" in l:
                            status = "OFF"
                except:
                    status = "MẤT KẾT NỐI"

                self.device_status[dev] = status
                self.device_updated[dev] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                # 🔥 update just 1 line
                self.refresh_one_row(dev)

                time.sleep(2)

        threading.Thread(target=worker, daemon=True).start()

    
    # =====================================================================
    #                             SEARCH BOX
    # =====================================================================
    def create_search_box(self, parent):
        frame = ttk.Frame(parent)
        frame.pack(fill="x", pady=5)

        ttk.Label(frame, text="Tìm kiếm: ").pack(side="left")
        self.search_var = tk.StringVar()
        ent = ttk.Entry(frame, textvariable=self.search_var)
        ent.pack(side="left", fill="x", expand=True)
        ent.bind("<KeyRelease>", lambda e: self.filter_device_list())

    # =====================================================================
    #                           DEVICE LIST
    # =====================================================================
    def create_device_list(self, parent):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)

        columns = ("index", "device", "ip", "status", "updated")

        self.device_table = ttk.Treeview(
            frame, columns=columns, show="headings", height=10
        )

        # ==== COLOR TAGS ====
        self.device_table.tag_configure("on", background="#e8f8f0")        # Xanh lá pastel
        self.device_table.tag_configure("off", background="#ffe5e5")       # Đỏ pastel (OFF)
        self.device_table.tag_configure("checking", background="#fff9cc")  # Vàng nhạt (Đang kiểm tra)
        self.device_table.tag_configure("error", background="#ffeccc")     # Amber pastel (MẤT KẾT NỐI)
        self.device_table.tag_configure("fade", background="#eef4ff")      # hiệu ứng nhấp nháy

        # Khai báo heading bình thường
        self.device_table.heading("index", text="#")
        self.device_table.heading("device", text="Mã thiết bị")
        self.device_table.heading("ip", text="IP Address")
        self.device_table.heading("status", text="Trạng thái")
        self.device_table.heading("updated", text="Cập nhật gần nhất")

        self.device_table.column("index", width=40, anchor="center")
        self.device_table.column("device", width=80, anchor="center")
        self.device_table.column("ip", width=150, anchor="center")
        self.device_table.column("status", width=120, anchor="center")
        self.device_table.column("updated", width=160, anchor="center")

        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.device_table.yview)
        self.device_table.configure(yscrollcommand=scrollbar.set)

        self.device_table.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Bind events
        self.device_table.bind("<Button-1>", self.on_left_click)
        self.device_table.bind("<Button-3>", self.on_right_click)
        self.device_table.bind("<Control-Button-1>", self.on_ctrl_click)
        self.device_table.bind("<Shift-Button-1>", self.on_shift_click)
        
        # Tắt selection khi click ra ngoài
        self.device_table.bind("<ButtonPress-1>", self.on_table_click)
        self.device_table.bind("<B1-Motion>", "")
        self.device_table.bind("<ButtonRelease-1>", self.on_table_release)
        
        # Vô hiệu hóa selection mặc định
        self.device_table["selectmode"] = "extended"

        # load data
        self.refresh_device_table()

    def build_group_options(self):
        groups = set()
        for dev in self.devices:
            if dev.isdigit():
                groups.add(dev[0] + "xx")  # 1xx , 2xx , 3xx ...
        return ["Tất cả"] + sorted(groups)


    def apply_filters(self):
        """Áp dụng lọc Group + Status + Search cùng lúc."""

        raw = self.search_var.get().lower().strip()

        # SEARCH filter
        if raw != "":
            for ch in [",", ";", "|", "/", "\\"]:
                raw = raw.replace(ch, " ")
            search_keys = [k for k in raw.split() if k.strip()]
            filter_ip = any("." in k for k in search_keys)
        else:
            search_keys = None
            filter_ip = False

        # GROUP filter
        group_val = self.filter_group_var.get()
        group_prefix = None
        if group_val != "Tất cả":
            group_prefix = group_val[0]  # "1xx" → "1"

        # STATUS filter
        status_val = self.filter_status_var.get().upper()

        # RUN FILTER
        self.device_table.delete(*self.device_table.get_children())
        rows = sorted(self.devices.items(), key=lambda x: int(x[0]))

        index = 1
        for dev, ip in rows:
            dev_l = dev.lower()
            ip_l = ip.lower()

            # --- 1) Filter SEARCH
            if search_keys:
                matched = False
                for key in search_keys:
                    if filter_ip:
                        if key in ip_l:
                            matched = True
                    else:
                        if key in dev_l:
                            matched = True
                if not matched:
                    continue

            # --- 2) Filter GROUP (1xx, 2xx...)
            if group_prefix and not dev.startswith(group_prefix):
                continue

            # --- 3) Filter STATUS
            cur_status = self.device_status.get(dev, "?").upper()

            if status_val != "TẤT CẢ":
                if status_val == "ĐANG KIỂM TRA…" and not cur_status.startswith("ĐANG"):
                    continue
                elif status_val != "ĐANG KIỂM TRA…" and cur_status != status_val:
                    continue

            # ---- ADD ROW
            tag = self.get_row_tag(cur_status)
            row_id = self.device_table.insert(
                "",
                "end",
                values=(index, dev, ip, self.device_status.get(dev, "?"), self.device_updated.get(dev,"")),
                tags=(tag,)
            )
            self.device_rowid[dev] = row_id
            index += 1

    def get_selected_devices(self):
        """Lấy danh sách các thiết bị được chọn."""
        selected_items = self.device_table.selection()
        devices = []
        for item in selected_items:
            values = self.device_table.item(item, 'values')
            if values and len(values) > 1:  # Đảm bảo có ít nhất 2 cột (index, device_id, ...)
                devices.append(str(values[1]))  # Lấy device_id từ cột thứ 2
        return devices

    def on_left_click(self, event):
        """Xử lý click chuột trái thông thường."""
        # Xác định hàng được click
        row_id = self.device_table.identify_row(event.y)
        if not row_id:
            self.device_table.selection_remove(self.device_table.selection())
            self.last_clicked = None
            return "break"
        
        # Nếu click thường (không phải Ctrl hoặc Shift)
        if not (event.state & 0x4 or event.state & 0x1):
            self.device_table.selection_set(row_id)
            self.last_clicked = row_id
            return "break"
            
        return "break"

    def on_ctrl_click(self, event):
        """Xử lý Ctrl+Click để chọn nhiều item."""
        row_id = self.device_table.identify_row(event.y)
        if not row_id:
            return "break"
            
        # Chỉ thực hiện khi đang giữ phím Ctrl
        if event.state & 0x4:  # Kiểm tra phím Ctrl
            # Toggle selection
            if row_id in self.device_table.selection():
                self.device_table.selection_remove(row_id)
                if self.last_clicked == row_id:
                    self.last_clicked = None
            else:
                self.device_table.selection_add(row_id)
                self.last_clicked = row_id
        
        return "break"

    def on_shift_click(self, event):
        """Xử lý Shift+Click để chọn một khoảng item."""
        row_id = self.device_table.identify_row(event.y)
        if not row_id:
            return "break"
            
        # Chỉ thực hiện khi đang giữ phím Shift và đã có item được chọn trước đó
        if event.state & 0x1 and self.last_clicked:  # Kiểm tra phím Shift
            # Lấy tất cả các item
            all_items = self.device_table.get_children()
            if not all_items:
                return "break"
                
            try:
                start_idx = all_items.index(self.last_clicked)
                end_idx = all_items.index(row_id)
                
                # Đảm bảo start_idx <= end_idx
                if start_idx > end_idx:
                    start_idx, end_idx = end_idx, start_idx
                    
                # Chọn tất cả các item trong khoảng
                for i in range(start_idx, end_idx + 1):
                    self.device_table.selection_add(all_items[i])
                
            except ValueError:
                pass
        else:
            # Nếu không giữ Shift, xử lý như click thường
            self.device_table.selection_set(row_id)
            self.last_clicked = row_id
            
        return "break"
        
    def on_table_click(self, event):
        """Xử lý khi click vào bảng."""
        # Nếu click vào vùng trống, bỏ chọn tất cả
        if not self.device_table.identify_region(event.x, event.y):
            self.device_table.selection_remove(self.device_table.selection())
            self.last_clicked = None
        # Nếu click thường (không phải Ctrl hoặc Shift)
        elif not (event.state & 0x4 or event.state & 0x1):
            row_id = self.device_table.identify_row(event.y)
            if row_id:
                self.device_table.selection_set(row_id)
                self.last_clicked = row_id
            
    def on_table_release(self, event):
        """Xử lý khi thả chuột sau khi click vào bảng."""
        pass

    def on_right_click(self, event):
        """Xử lý khi click chuột phải vào bảng."""
        # Xác định hàng được click
        row_id = self.device_table.identify_row(event.y)
        
        # Nếu click vào vùng trống, không làm gì cả
        if not row_id:
            return
            
        # Nếu click vào hàng chưa được chọn, chọn hàng đó
        if row_id not in self.device_table.selection():
            self.device_table.selection_set(row_id)
            self.last_clicked = row_id
        
        # Hiển thị menu ngữ cảnh
        try:
            self.right_menu.tk_popup(event.x_root, event.y_root)
        finally:
            # Đảm bảo menu đóng khi click ra ngoài
            self.right_menu.grab_release()

    def menu_action(self, cmd):
        """Xử lý hành động từ menu ngữ cảnh cho nhiều thiết bị được chọn."""
        selected_devices = self.get_selected_devices()
        if not selected_devices:
            return
            
        # Hiển thị xác nhận nếu có nhiều hơn 1 thiết bị
        if len(selected_devices) > 1:
            confirm = messagebox.askyesno(
                "Xác nhận",
                f"Bạn có chắc chắn muốn thực hiện '{cmd}' cho {len(selected_devices)} thiết bị đã chọn?"
            )
            if not confirm:
                return
        
        # Nếu chỉ có 1 thiết bị, chạy bình thường
        if len(selected_devices) == 1:
            device_id = selected_devices[0]
            threading.Thread(
                target=self.run_direct, 
                args=(device_id, cmd), 
                daemon=True
            ).start()
        else:
            # Nhiều thiết bị, gom lại thành 1 lần chạy
            threading.Thread(
                target=self.run_multiple_direct,
                args=(selected_devices, cmd),
                daemon=True
            ).start()

    def run_multiple_direct(self, devices, cmd):
        """Chạy lệnh cho nhiều thiết bị và gom kết quả."""
        # Hiển thị thông báo bắt đầu
        timestamp = datetime.now().strftime("%H:%M")
        self.log(f"\n{'='*20} {timestamp} {'='*60}")
        
        # Chạy lệnh cho từng thiết bị
        for device_id in devices:
            ip = self.devices[device_id]
            try:
                self.stop_flag = False
                for line in run_ipmi(ip, cmd, self):
                    if "ipmitool" in line and "is not recognized" in line:
                        continue  # Bỏ qua thông báo lỗi ipmitool
                    self.log(line)
                
                # Cập nhật trạng thái
                cmd_names = {
                    "on": "Bật máy",
                    "off": "Tắt máy",
                    "reset": "Khởi động lại",
                    "status": "Kiểm tra trạng thái"
                }
                action = cmd_names.get(cmd, f"lệnh {cmd}")
                self.log(f"→ {device_id}")
                self.update_status_after_action(device_id, ip)
                
            except Exception as e:
                self.log(f"Lỗi {device_id}: {str(e)}")
                self.device_status[device_id] = "LỖI"
                self.device_updated[device_id] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.refresh_one_row(device_id)
                
    def refresh_device_table(self, filter_keys=None, filter_ip=False):
        self.device_table.delete(*self.device_table.get_children())

        rows = sorted(self.devices.items(), key=lambda x: int(x[0]))

        index = 1
        for dev, ip in rows:
            dev_l = dev.lower()
            ip_l = ip.lower()

            if filter_keys:
                matched = False
                for key in filter_keys:
                    if filter_ip:
                        if key in ip_l:
                            matched = True
                    else:
                        if key in dev_l:
                            matched = True
                if not matched:
                    continue

            status = self.device_status.get(dev, "?")
            updated = self.device_updated.get(dev, "")

            tag = self.get_row_tag(status)

            row_id = self.device_table.insert(
                "",
                "end",
                values=(index, dev, ip, status, updated),
                tags=(tag,)
            )

            self.device_rowid[dev] = row_id

            index += 1

    def refresh_one_row(self, dev):
        """Cập nhật 1 dòng duy nhất (không reload toàn bảng)."""
        try:
            if dev not in self.device_rowid:
                return

            row_id = self.device_rowid[dev]
            
            # Kiểm tra xem row_id có còn tồn tại trong bảng không
            if not self.device_table.exists(row_id):
                # Nếu không tồn tại, cần refresh lại toàn bộ bảng
                self.after(100, self.refresh_device_table)
                return
                
            ip = self.devices[dev]
            status = self.device_status.get(dev, "?")
            updated = self.device_updated.get(dev, "")

            # Lấy index hiện tại nếu có, nếu không dùng index mới
            try:
                old_vals = self.device_table.item(row_id, "values")
                index = old_vals[0] if old_vals else 1
            except tk.TclError:
                index = 1

            tag = self.get_row_tag(status)

            # Cập nhật dòng nếu vẫn tồn tại
            if self.device_table.exists(row_id):
                self.device_table.item(row_id,
                                    values=(index, dev, ip, status, updated),
                                    tags=(tag,))
                self.animate_row(row_id)
                
        except Exception as e:
            # Bỏ qua lỗi và đánh dấu thiết bị là mất kết nối
            self.device_status[dev] = "MẤT KẾT NỐI"
            self.device_updated[dev] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def animate_row(self, row_id):
        """Nhấp nháy nhẹ khi row thay đổi."""
        try:
            # apply fade tag
            self.device_table.item(row_id, tags=("fade",))

            def restore():
                values = self.device_table.item(row_id, "values")
                status = values[3]
                tag = self.get_row_tag(status)
                self.device_table.item(row_id, tags=(tag,))

            self.root.after(200, restore)

        except:
            pass

    def enable_auto_update(self):
        """Bật Auto update every N giây."""
        try:
            interval = int(self.auto_update_var.get())
            if interval < 3:
                messagebox.showwarning("Lỗi", "Thời gian phải >= 3 giây")
                return
            self.auto_update_interval = interval
        except:
            messagebox.showerror("Lỗi", "Giá trị không hợp lệ!")
            return

        if not self.auto_update_enabled:
            self.auto_update_enabled = True
            self.log(f"⏱ Auto update bật mỗi {self.auto_update_interval} giây.")
            self.schedule_auto_update()


    def disable_auto_update(self):
        """Tắt auto update."""
        self.auto_update_enabled = False
        self.log("⏹ Đã tắt auto update.")

    def schedule_auto_update(self):
        """Lặp lại sau mỗi N giây nếu đang bật."""
        if not self.auto_update_enabled:
            return

        # chạy update_all_status ở thread riêng
        threading.Thread(target=self.update_all_status, daemon=True).start()

        # đặt lịch lần tiếp theo
        self.root.after(self.auto_update_interval * 1000, self.schedule_auto_update)

    def filter_device_list(self):
        self.apply_filters()

        if raw == "":
            self.refresh_device_table()
            return

        # Tách key: space, dấu phẩy
        for ch in [",", ";", "|", "/", "\\"]:
            raw = raw.replace(ch, " ")

        keys = [k.strip() for k in raw.split() if k.strip()]

        # Nếu có dấu chấm → search IP
        filter_ip = any("." in k for k in keys)

        self.refresh_device_table(filter_keys=keys, filter_ip=filter_ip)

    def get_row_tag(self, status):
        s = status.upper()
        if s == "ON":
            return "on"
        if s == "OFF":
            return "off"
        if s in ["MẤT KẾT NỐI", "ERROR"]:
            return "error"
        if s.startswith("ĐANG"):
            return "checking"
        return ""
    
    # =====================================================================
    #                           OUTPUT BOX
    # =====================================================================
    def create_output_box(self, parent):
        frame = ttk.LabelFrame(parent, text="Thông báo", padding=5)
        frame.pack(fill="both", pady=5, expand=True)

        # Tạo style cho Text widget
        style = ttk.Style()
        style.configure("Black.TFrame", background="black")
        
        # Tạo frame chứa Text widget để có thể tùy chỉnh viền
        text_frame = ttk.Frame(frame, style="Black.TFrame", padding=1)
        text_frame.pack(fill="both", expand=True)

        # Output text với nền đen chữ trắng, chiều cao 40% màn hình
        screen_height = self.root.winfo_screenheight()
        text_height = int(screen_height * 0.4) // 16  # Convert to number of lines (assuming ~16px per line)
        
        self.output = tk.Text(
            text_frame,
            wrap="word",
            height=text_height,      # Chiều cao 40% màn hình
            bg="black",
            fg="white",            # Màu chữ trắng
            insertbackground="white",  # Màu con trỏ nhập liệu
            font=("Consolas", 10, "normal"),
            state="disabled",
            bd=0,                   # Bỏ viền mặc định
            highlightthickness=0,    # Bỏ highlight khi focus
            padx=5,                 # Thêm padding cho đẹp
            pady=5
        )
        self.output.pack(fill="both", expand=True)

        # Action buttons
        btn = ttk.Frame(frame)
        btn.pack(fill="x", pady=5)

    def stop_current_command(self):
        """Dừng tiến trình IPMI đang chạy."""
        self.stop_flag = True

        if self.current_process:
            try:
                self.current_process.terminate()
            except:
                pass

        self.log("⚠️ Đã dừng lệnh đang chạy.")
        self.current_process = None

    def clear_output(self):
        self.output.config(state="normal")
        self.output.delete("1.0", "end")
        self.output.config(state="disabled")

    def log(self, text):
        self.output.config(state="normal")
        # Only add newline if the text doesn't already end with one
        suffix = "\n" if not text.endswith("\n") else ""
        self.output.insert("end", text + suffix)
        self.output.see("end")
        self.output.config(state="disabled")
# =====================================================================
#                                RUN
# =====================================================================
if __name__ == "__main__":
    root = tk.Tk()
    app = IPMIApp(root)
    root.mainloop()
