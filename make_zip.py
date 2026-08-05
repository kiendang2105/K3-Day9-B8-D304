"""make_zip.py — dựng submission.zip theo cấu trúc đầy đủ.

    submission.zip
    |- output/EC_001.json .. EC_050.json
    |- architecture.md
    |- trace.jsonl
    +- metadata.json

trace.jsonl và metadata.json lấy từ logging/ nhưng đặt ở GỐC zip.
Tuyệt đối không đưa vào: .env, .venv, __pycache__, cache LLM, trace_parts, .git.

Chạy audit.py trước; audit fail thì DỪNG, không đóng zip — tránh nộp bộ output
không tái tạo được từ source.

    python make_zip.py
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
ZIP_PATH = os.path.join(ROOT, "submission.zip")

# Không bao giờ được lọt vào zip
FORBIDDEN = (".env", ".venv", "__pycache__", "llm_cache", ".git", "trace_parts",
             ".pyc", "Thumbs.db", ".DS_Store", "site-packages")


def run_audit():
    print("=== [1/3] audit.py ===")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "audit.py")], cwd=ROOT,
                       text=True, encoding="utf-8", errors="replace",
                       capture_output=True)
    tail = [l for l in r.stdout.splitlines() if l.strip()][-3:]
    for l in tail:
        print("  " + l)
    if r.stderr.strip():
        print(r.stderr)
    return r.returncode == 0


def build():
    print("=== [2/3] đóng submission.zip ===")
    names = sorted(os.path.basename(p)
                   for p in glob.glob(os.path.join(OUT_DIR, "EC_*.json")))
    expected_out = ["EC_%03d.json" % i for i in range(1, 51)]
    if names != expected_out:
        print("  X output/ không đúng 50 file EC_001..EC_050")
        print("    thiếu: %s" % sorted(set(expected_out) - set(names))[:5])
        print("    thừa : %s" % sorted(set(names) - set(expected_out))[:5])
        return False

    extras = [(os.path.join(ROOT, "architecture.md"), "architecture.md"),
              (os.path.join(LOG_DIR, "trace.jsonl"), "trace.jsonl"),
              (os.path.join(LOG_DIR, "metadata.json"), "metadata.json")]
    for src, arc in extras:
        if not os.path.exists(src) or os.path.getsize(src) == 0:
            print("  X thiếu hoặc rỗng: %s" % src)
            return False

    if os.path.exists(ZIP_PATH):
        os.remove(ZIP_PATH)
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            z.write(os.path.join(OUT_DIR, n), arcname="output/" + n)
        for src, arc in extras:
            z.write(src, arcname=arc)
    return True


def verify():
    print("=== [3/3] kiểm chứng nội dung zip ===")
    expected = sorted(["output/EC_%03d.json" % i for i in range(1, 51)]
                      + ["architecture.md", "trace.jsonl", "metadata.json"])
    with zipfile.ZipFile(ZIP_PATH) as z:
        members = sorted(z.namelist())
        if members != expected:
            print("  X danh sách file sai")
            print("    thiếu: %s" % sorted(set(expected) - set(members))[:5])
            print("    thừa : %s" % sorted(set(members) - set(expected))[:5])
            return False

        bad = [m for m in members if any(f in m for f in FORBIDDEN)]
        if bad:
            print("  X zip chứa file cấm: %s" % bad)
            return False

        for m in members:                       # mọi JSON phải parse được
            if m.endswith(".json"):
                json.loads(z.read(m).decode("utf-8"))

        cases = set()                           # trace phải là JSONL đủ 50 case
        for line in z.read("trace.jsonl").decode("utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                if rec.get("case_id"):
                    cases.add(rec["case_id"])
        if len(cases) != 50:
            print("  X trace.jsonl chỉ có %d case, cần 50" % len(cases))
            return False

        meta = json.loads(z.read("metadata.json").decode("utf-8"))
        over = [m for m in meta.get("models", []) if m.get("params_b", 0) > 10.0]
        if over:
            print("  X metadata khai model vượt 10B: %s" % over)
            return False

    print("  OK 50 JSON trong output/ + 3 tài liệu ở gốc")
    print("  OK trace.jsonl đủ 50 case, mọi JSON parse được")
    print("  OK %d model khai báo, đều <= 10B" % len(meta.get("models", [])))
    print("  OK không có .env / .venv / cache / __pycache__ / trace_parts")
    return True


def main():
    if not run_audit():
        print("\nDỪNG: audit thất bại, KHÔNG đóng zip.")
        return 1
    if not build():
        print("\nDỪNG: đóng zip thất bại.")
        return 1
    if not verify():
        print("\nDỪNG: zip không qua kiểm chứng.")
        return 1
    print("\nXONG: %s (%.1f KB)" % (os.path.basename(ZIP_PATH),
                                    os.path.getsize(ZIP_PATH) / 1024.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
