"""make_submission.py — đóng gói nộp bài, có gate.

Trình tự bắt buộc:
  1. chạy audit.py; fail -> DỪNG, không đóng zip
  2. đóng zip CHỈ 50 file EC_001.json..EC_050.json, arcname trần, không thư mục
     lồng, không .gitkeep / Thumbs.db / file lạ
  3. checklist deliverable phía repo (điểm bị mất nhiều nhất ở phút chót)

    python make_submission.py
"""
import glob
import json
import os
import subprocess
import sys
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, "output")
LOG_DIR = os.path.join(ROOT, "logging")
ZIP_PATH = os.path.join(ROOT, "output.zip")          # README muc 8: chỉ 50 JSON
SUBMISSION_PATH = os.path.join(ROOT, "submission.zip")  # bản đầy đủ kèm tài liệu

# Không bao giờ được lọt vào zip
FORBIDDEN = (".env", ".venv", "__pycache__", "llm_cache", ".git",
             "trace_parts", ".pyc", "Thumbs.db", ".DS_Store")


def run_audit():
    print("=== [1/3] audit.py ===")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "audit.py")],
                       cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                       capture_output=True)
    print(r.stdout)
    if r.stderr.strip():
        print(r.stderr)
    return r.returncode == 0


def build_zip():
    print("=== [2/3] đóng zip ===")
    names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(OUT_DIR, "EC_*.json")))
    expected = ["EC_%03d.json" % i for i in range(1, 51)]
    if names != expected:
        print("  X danh sách file KHÔNG đúng 50 file EC_001..EC_050")
        print("    thiếu: %s" % sorted(set(expected) - set(names)))
        print("    thừa : %s" % sorted(set(names) - set(expected)))
        return False

    for n in names:  # mỗi file phải parse được thành JSON
        with open(os.path.join(OUT_DIR, n), encoding="utf-8") as f:
            json.load(f)

    if os.path.exists(ZIP_PATH):
        os.remove(ZIP_PATH)
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            z.write(os.path.join(OUT_DIR, n), arcname=n)   # arcname trần

    with zipfile.ZipFile(ZIP_PATH) as z:
        members = sorted(z.namelist())
    if members != expected:
        print("  X nội dung zip sai: %s" % members[:5])
        return False
    print("  OK %s — đúng %d file, arcname trần, không thư mục lồng"
          % (os.path.basename(ZIP_PATH), len(members)))
    return build_submission_zip(names)


def build_submission_zip(names):
    """submission.zip — cấu trúc đầy đủ kèm tài liệu:

        submission.zip
        |- output/EC_001.json .. EC_050.json
        |- architecture.md
        |- trace.jsonl
        +- metadata.json

    trace.jsonl và metadata.json nằm ở GỐC zip (không giữ thư mục logging/).
    """
    print("  --- submission.zip (kèm tài liệu) ---")
    extras = [
        (os.path.join(ROOT, "architecture.md"), "architecture.md"),
        (os.path.join(LOG_DIR, "trace.jsonl"), "trace.jsonl"),
        (os.path.join(LOG_DIR, "metadata.json"), "metadata.json"),
    ]
    for src, arc in extras:
        if not os.path.exists(src) or os.path.getsize(src) == 0:
            print("  X thiếu hoặc rỗng: %s" % src)
            return False

    if os.path.exists(SUBMISSION_PATH):
        os.remove(SUBMISSION_PATH)
    with zipfile.ZipFile(SUBMISSION_PATH, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            z.write(os.path.join(OUT_DIR, n), arcname="output/" + n)
        for src, arc in extras:
            z.write(src, arcname=arc)

    expected = ["output/EC_%03d.json" % i for i in range(1, 51)] + \
               ["architecture.md", "metadata.json", "trace.jsonl"]
    with zipfile.ZipFile(SUBMISSION_PATH) as z:
        members = sorted(z.namelist())
        # mọi JSON trong zip phải parse được
        for m in members:
            if m.endswith(".json"):
                json.loads(z.read(m).decode("utf-8"))
        # trace phải là JSONL hợp lệ và có đủ 50 case
        cases = set()
        for line in z.read("trace.jsonl").decode("utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                if rec.get("case_id"):
                    cases.add(rec["case_id"])
        if len(cases) != 50:
            print("  X trace.jsonl chỉ có %d case, cần 50" % len(cases))
            return False

    if members != sorted(expected):
        print("  X nội dung submission.zip sai")
        print("    thiếu: %s" % sorted(set(expected) - set(members))[:5])
        print("    thừa : %s" % sorted(set(members) - set(expected))[:5])
        return False

    bad = [m for m in members if any(f in m for f in FORBIDDEN)]
    if bad:
        print("  X zip chứa file cấm: %s" % bad)
        return False

    size = os.path.getsize(SUBMISSION_PATH)
    print("  OK submission.zip — 50 JSON trong output/ + 3 tài liệu ở gốc "
          "(%.1f KB)" % (size / 1024.0))
    print("     không có .env / .venv / cache / __pycache__ / trace_parts")
    return True


def repo_checklist():
    print("=== [3/3] checklist deliverable repo ===")
    ok = True
    for rel in ["architecture.md", "individual_5SoCuoiMHV_HoVaTen.md",
                "logging/trace.jsonl", "logging/metadata.json"]:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p) or os.path.getsize(p) == 0:
            print("  X thiếu hoặc rỗng: %s" % rel)
            ok = False
        else:
            print("  OK %s (%d bytes)" % (rel, os.path.getsize(p)))

    # .env KHÔNG được tracked
    r = subprocess.run(["git", "ls-files", "--error-unmatch", ".env"],
                       cwd=ROOT, capture_output=True, text=True)
    if r.returncode == 0:
        print("  X .env ĐANG BỊ TRACK trong git — phải gỡ ngay")
        ok = False
    else:
        print("  OK .env không bị track")

    # tên model phải nằm trong source đã commit (README muc 9.4)
    cfg = os.path.join(ROOT, "src", "config.py")
    if os.path.exists(cfg):
        with open(cfg, encoding="utf-8") as f:
            body = f.read()
        if "MODEL_ROSTER" in body and "model_id" in body:
            print("  OK tên model khai báo trong src/config.py")
        else:
            print("  X không tìm thấy khai báo model trong src/config.py")
            ok = False

    # worktree phải sạch (README muc 9.3: commit source TRƯỚC khi nộp zip)
    r = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                       capture_output=True, text=True)
    dirty = [l for l in r.stdout.splitlines()
             if l.strip() and not l.endswith("output.zip")]
    if dirty:
        print("  ! worktree CHƯA commit hết (%d mục) — commit + push trước khi nộp:"
              % len(dirty))
        for l in dirty[:8]:
            print("      %s" % l)
        ok = False
    else:
        print("  OK worktree sạch")
    return ok


def main():
    if not run_audit():
        print("\nDỪNG: audit thất bại, KHÔNG đóng zip.")
        return 1
    if not build_zip():
        print("\nDỪNG: đóng zip thất bại.")
        return 1
    ok = repo_checklist()
    print("\n%s" % ("SẴN SÀNG NỘP: submission.zip (đầy đủ) và output.zip (chỉ 50 JSON)"
                    if ok else
                    "ZIP ĐÃ TẠO nhưng checklist repo còn thiếu — xử lý trước khi nộp."))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
