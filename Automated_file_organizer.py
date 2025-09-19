# Automated Advanced file organizer
# - Tkinter GUI with Browse folder, Run Now, Start Scheduler, Stop Scheduler, Undo Last Operation
# - Scheduling using `schedule` library to run every X minutes (runs in background thread)
# - Undo operation saved to operations.json (can move files back)
# - Avoids overwriting by appending suffix if destination exists

import os
import shutil
import json
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
import traceback

# schedule is optional dependency - used only for scheduling feature
try:
    import schedule
except Exception:
    schedule = None

# ---------------- Configuration ----------------
OPERATIONS_FILE = "operations.json"   # stores history of operations for undo
LOG_FILE_NAME = "log.txt"   # human-readable log inside the organized folder
DEFAULT_INTERVAL_MIN = 10             # default schedule interval (minutes)
# -----------------------------------------------


def safe_write_log(folder_path, text):
    # Append log text to folder_path/LOG_FILE_NAME using UTF-8
    try:
        log_path = os.path.join(folder_path, LOG_FILE_NAME)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        # fallback (never fail program)
        try:
            with open(os.path.join(folder_path, LOG_FILE_NAME), "a", encoding="utf-8", errors="replace") as f:
                f.write(text + "\n")
        except Exception:
            pass


def _unique_dest(path):

    # If path exists, append a counter suffix before extension
    
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    counter = 1
    while True:
        candidate = f"{base} ({counter}){ext}"
        if not os.path.exists(candidate):
            return candidate
        counter += 1


def organize_files(folder_path, logger=None):
    
    #  Organize files in folder_path into category folders.
    
    ops = {"timestamp": datetime.utcnow().isoformat() + "Z", "folder": folder_path, "moved": [], "errors": []}
    try:
        if not os.path.isdir(folder_path):
            raise NotADirectoryError(f"Not a directory: {folder_path}")

        for filename in os.listdir(folder_path):
            file_path = os.path.join(folder_path, filename)

            # skip directories and the log/operations files to avoid re-moving them
            if os.path.isdir(file_path):
                continue
            lower = filename.lower()
            if filename in (LOG_FILE_NAME, OPERATIONS_FILE):
                continue

            # category detection
            if lower.endswith((".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp")):
                category = "Images"
            elif lower.endswith((".mp4", ".mkv", ".avi", ".mov", ".wmv")):
                category = "Videos"
            elif lower.endswith((".pdf", ".docx", ".doc", ".txt", ".pptx", ".ppt")):
                category = "Documents"
            elif lower.endswith((".mp3", ".wav", ".flac", ".aac")):
                category = "Music"
            elif lower.endswith((".zip", ".rar", ".7z", ".tar", ".gz", ".exe", ".msi", ".apk")):
                category = "Archives_and_Installers"
            else:
                category = "Others"

            target_folder = os.path.join(folder_path, category)
            os.makedirs(target_folder, exist_ok=True)

            dest_path = os.path.join(target_folder, filename)
            dest_path = _unique_dest(dest_path)

            try:
                shutil.move(file_path, dest_path)
                ops["moved"].append({"src": file_path, "dst": dest_path})
                line = f"Moved: {filename} -> {target_folder}"
                safe_write_log(folder_path, line)
                if logger:
                    logger(line)
            except Exception as e_move:
                err = f"Failed to move {file_path}: {e_move}"
                ops["errors"].append(err)
                safe_write_log(folder_path, err)
                if logger:
                    logger(err)

    except Exception as e:
        tb = traceback.format_exc()
        ops["errors"].append(str(e))
        ops["errors"].append(tb)
        if logger:
            logger(f"Organizer failure: {e}")
        # still write ops
    # Save ops to operations file for undo history
    try:
        ops_path = os.path.join(folder_path, OPERATIONS_FILE)
        history = []
        if os.path.exists(ops_path):
            try:
                with open(ops_path, "r", encoding="utf-8") as f:
                    history = json.load(f)
            except Exception:
                history = []
        history.append(ops)
        with open(ops_path, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except Exception as e_write:
        if logger:
            logger(f"Could not save operations history: {e_write}")
    return ops


def undo_last_operation(folder_path, logger=None):

    # Undo the last saved operation for folder_path, moving files back.
    # Returns summary dict with moved_back and errors.

    ops_path = os.path.join(folder_path, OPERATIONS_FILE)
    summary = {"moved_back": [], "errors": [], "undone_timestamp": datetime.utcnow().isoformat() + "Z"}
    if not os.path.exists(ops_path):
        msg = "No operations history found."
        if logger:
            logger(msg)
        return {"errors": [msg]}

    try:
        with open(ops_path, "r", encoding="utf-8") as f:
            history = json.load(f)
    except Exception as e:
        return {"errors": [f"Cannot read operations history: {e}"]}

    if not history:
        return {"errors": ["Operations history empty."]}

    last = history.pop()  # remove last operation
    # attempt to move files back in reverse order (destination -> source)
    for item in reversed(last.get("moved", [])):
        src = item.get("dst")
        dst = item.get("src")
        if not src or not dst:
            summary["errors"].append(f"Malformed record: {item}")
            continue
        if not os.path.exists(src):
            summary["errors"].append(f"Source missing for undo: {src}")
            continue
        # ensure destination directory exists
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        safe_dst = _unique_dest(dst)
        try:
            shutil.move(src, safe_dst)
            summary["moved_back"].append({"from": src, "to": safe_dst})
            line = f"Undo: moved {os.path.basename(src)} back to {os.path.dirname(safe_dst)}"
            safe_write_log(folder_path, line)
            if logger:
                logger(line)
        except Exception as e:
            summary["errors"].append(f"Failed to move back {src} -> {dst}: {e}")
            if logger:
                logger(f"Failed to move back {src} -> {dst}: {e}")
    # write updated history back
    try:
        with open(ops_path, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except Exception as e:
        summary["errors"].append(f"Could not update operations history file: {e}")
    return summary


# ---------------- GUI & Scheduling ----------------
class OrganizerApp:
    def __init__(self, root):
        self.root = root
        root.title("Advanced File Organizer")
        root.geometry("700x500")

        # Selected folder variable
        self.folder_var = tk.StringVar()
        self.interval_var = tk.IntVar(value=DEFAULT_INTERVAL_MIN)
        self.scheduler_running = False
        self.scheduler_thread = None
        self.scheduler_job = None

        # UI elements
        frm = tk.Frame(root, padx=10, pady=10)
        frm.pack(fill=tk.BOTH, expand=True)

        tk.Label(frm, text="Folder to organize:").grid(row=0, column=0, sticky="w")
        tk.Entry(frm, textvariable=self.folder_var, width=60).grid(row=0, column=1, padx=4)
        tk.Button(frm, text="Browse", command=self.browse_folder).grid(row=0, column=2, padx=4)

        tk.Label(frm, text="Schedule interval (minutes):").grid(row=1, column=0, sticky="w", pady=(8,0))
        tk.Entry(frm, textvariable=self.interval_var, width=8).grid(row=1, column=1, sticky="w", pady=(8,0))

        btn_frame = tk.Frame(frm)
        btn_frame.grid(row=2, column=0, columnspan=3, pady=(10, 6), sticky="w")
        tk.Button(btn_frame, text="Run Now", command=self.run_now).pack(side=tk.LEFT, padx=4)
        tk.Button(btn_frame, text="Start Scheduler", command=self.start_scheduler).pack(side=tk.LEFT, padx=4)
        tk.Button(btn_frame, text="Stop Scheduler", command=self.stop_scheduler).pack(side=tk.LEFT, padx=4)
        tk.Button(btn_frame, text="Undo Last", command=self.undo_last).pack(side=tk.LEFT, padx=4)
        tk.Button(btn_frame, text="Open Log Folder", command=self.open_folder).pack(side=tk.LEFT, padx=4)

        # status / log area
        tk.Label(frm, text="Activity Log:").grid(row=3, column=0, sticky="w", pady=(8,0))
        self.log_text = scrolledtext.ScrolledText(frm, height=18)
        self.log_text.grid(row=4, column=0, columnspan=3, sticky="nsew")
        frm.grid_rowconfigure(4, weight=1)
        frm.grid_columnconfigure(1, weight=1)

        # add a status bar
        self.status_var = tk.StringVar(value="Ready")
        tk.Label(root, textvariable=self.status_var, bd=1, relief=tk.SUNKEN, anchor="w").pack(fill=tk.X, side=tk.BOTTOM)

    def log(self, message):
        t = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.log_text.insert(tk.END, f"[{t}] {message}\n")
        self.log_text.see(tk.END)
        self.status_var.set(message)

    def browse_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.folder_var.set(path)

    def open_folder(self):
        path = self.folder_var.get().strip()
        if not path:
            messagebox.showinfo("Info", "No folder selected.")
            return
        try:
            if os.name == "nt":
                os.startfile(path)
            elif os.name == "posix":
                # mac/linux
                import subprocess
                subprocess.Popen(["xdg-open", path])
        except Exception as e:
            messagebox.showerror("Error", f"Could not open folder: {e}")

    def validate_folder(self):
        folder = self.folder_var.get().strip()
        if not folder:
            messagebox.showwarning("Warning", "Please select a folder first.")
            return None
        if not os.path.isdir(folder):
            messagebox.showerror("Error", "Selected path is not a directory.")
            return None
        return folder

    def run_now(self):
        folder = self.validate_folder()
        if not folder:
            return
        self.log(f"Starting organization for: {folder}")
        threading.Thread(target=self._run_and_log, args=(folder,), daemon=True).start()

    def _run_and_log(self, folder):
        ops = organize_files(folder, logger=self.log)
        moved = len(ops.get("moved", []))
        errors = len(ops.get("errors", []))
        self.log(f"Done. Moved: {moved}, errors: {errors}")

    def start_scheduler(self):
        if schedule is None:
            messagebox.showerror("Missing Library", "The 'schedule' library is required for scheduling. Install it with: pip install schedule")
            return

        folder = self.validate_folder()
        if not folder:
            return
        interval = self.interval_var.get()
        if interval <= 0:
            messagebox.showerror("Error", "Interval must be positive integer minutes.")
            return

        # stop existing scheduler if running
        self.stop_scheduler()

        # schedule job
        def job():
            self.log(f"Scheduled run starting for: {folder}")
            organize_files(folder, logger=self.log)
            self.log("Scheduled run finished.")

        schedule.clear()  # remove old jobs
        schedule.every(interval).minutes.do(job)
        self.scheduler_running = True
        self.scheduler_thread = threading.Thread(target=self._scheduler_loop, daemon=True)
        self.scheduler_thread.start()
        self.log(f"Scheduler started (every {interval} minutes).")

    def _scheduler_loop(self):
        try:
            while self.scheduler_running:
                schedule.run_pending()
                time.sleep(1)
        except Exception as e:
            self.log(f"Scheduler loop error: {e}")

    def stop_scheduler(self):
        if self.scheduler_running:
            self.scheduler_running = False
            schedule.clear()
            self.log("Scheduler stopped.")
        else:
            self.log("Scheduler was not running.")

    def undo_last(self):
        folder = self.validate_folder()
        if not folder:
            return
        confirm = messagebox.askyesno("Confirm Undo", "Undo last operation? This will attempt to move files back.")
        if not confirm:
            return
        self.log("Undoing last operation...")
        summary = undo_last_operation(folder, logger=self.log)
        moved = len(summary.get("moved_back", []))
        errors = len(summary.get("errors", []))
        self.log(f"Undo complete. Moved back: {moved}, errors: {errors}")


def main():
    root = tk.Tk()
    app = OrganizerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
