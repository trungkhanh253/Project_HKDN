#!/usr/bin/env python3
"""
Kiểm tra contract MBF phía SERVER 

Chạy (PowerShell, trong thư mục server, server đang chạy):
    $env:TEST_PHOTO="C:\\duong\\dan\\anh_1_mat_ro.jpg"
    python mbf_contract_check.py

Biến môi trường (đều có mặc định):
    BASE_URL         http://localhost:5000/api/v1
    ADMIN_EMAIL / ADMIN_PASSWORD   admin@hkdn.edu.vn / admin123
    LECT_EMAIL  / LECT_PASSWORD    lecturer@hkdn.edu.vn / lecturer123
    TEST_SUBJECT_ID  MH090 (môn của giảng viên trên)
    TEST_PHOTO       ảnh 1 khuôn mặt rõ, JPEG/PNG <= 5 MB (bỏ trống thì bỏ qua nhóm C)
    RUN_ATTENDANCE   đặt 1 để thử luôn /attendance/face (sẽ ghi 1 dòng điểm danh)

Kết quả: in bảng PASS / FAIL / INFO / SKIP và ghi ket_qua_mbf_contract.csv.
Lưu ý: ảnh test chỉ được đăng ký cho MỘT mã đang sống (server chặn trùng mặt).
Script tự xóa các sinh viên ZCHK... nó tạo ra khi chạy xong.
"""
import csv
import os
import sys
import time

import requests

BASE = os.getenv("BASE_URL", "http://localhost:5000/api/v1").rstrip("/")
ADMIN = (os.getenv("ADMIN_EMAIL", "admin@hkdn.edu.vn"), os.getenv("ADMIN_PASSWORD", "admin123"))
LECT = (os.getenv("LECT_EMAIL", "lecturer@hkdn.edu.vn"), os.getenv("LECT_PASSWORD", "lecturer123"))
SUBJECT = os.getenv("TEST_SUBJECT_ID", "MH090")
PHOTO = os.getenv("TEST_PHOTO", "")
RUN_ATT = os.getenv("RUN_ATTENDANCE", "") == "1"
TIMEOUT = 40
DUMMY_HASH = "$checkin$1$600$contractcheck"

results = []
created = []


def rec(cid, name, status, note=""):
    results.append((cid, name, status, str(note)))
    print(f"[{status:4}] {cid} {name}" + (f" -> {note}" if note else ""))


def check(cid, name, ok, note=""):
    rec(cid, name, "PASS" if ok else "FAIL", note)
    return ok


def login(creds):
    r = requests.post(f"{BASE}/auth/login", json={"email": creds[0], "password": creds[1]}, timeout=TIMEOUT)
    if r.status_code != 200:
        return None
    return r.json().get("access_token")


def hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


def err_code(resp):
    try:
        return resp.json().get("error", {}).get("code")
    except Exception:
        return None


def register(tok, sid, with_hash=True):
    data = {"student_id": sid, "full_name": "Contract Check", "subject_id": SUBJECT}
    if with_hash:
        data["checkin_password"] = DUMMY_HASH
    with open(PHOTO, "rb") as fh:
        files = {"photo": (os.path.basename(PHOTO), fh, "image/jpeg")}
        return requests.post(f"{BASE}/students", headers=hdr(tok), data=data, files=files, timeout=TIMEOUT)


def pull_all(tok, after_seq=0, limit=500, max_pages=10):
    rows, cursor, pages = [], after_seq, 0
    while pages < max_pages:
        r = requests.get(f"{BASE}/sync/pull", headers=hdr(tok),
                         params={"after_seq": cursor, "limit": limit}, timeout=TIMEOUT)
        if r.status_code != 200:
            return r, rows
        body = r.json()
        rows.extend((body.get("changes") or {}).get("students") or [])
        pages += 1
        if not body.get("has_more"):
            return r, rows
        cursor = body.get("next_seq", cursor)
    return r, rows


def main():
    # ---------- A. Đăng nhập ----------
    admin_tok = login(ADMIN)
    lect_tok = login(LECT)
    check("A1", "Đăng nhập admin", bool(admin_tok))
    check("A2", "Đăng nhập giảng viên", bool(lect_tok))
    if not (admin_tok and lect_tok):
        finish()
        return

    # ---------- B. Pull (giảng viên) ----------
    r, rows = pull_all(lect_tok)
    ok = check("B1", "GET /sync/pull trả 200", r.status_code == 200, r.status_code)
    if ok:
        body = r.json()
        missing = [k for k in ("changes", "next_seq", "has_more", "latest_seq") if k not in body]
        check("B2", "Pull có đủ changes/next_seq/has_more/latest_seq", not missing, f"thiếu: {missing}" if missing else "")
        if rows:
            fields = sorted(rows[0].keys())
            rec("B3", "Các trường sinh viên trong pull", "INFO", ", ".join(fields))
            model_fields = [k for k in fields if "model" in k.lower()]
            rec("B4", "Trường nhận diện model (tên chứa 'model')", "INFO" if model_fields else "FAIL",
                ", ".join(model_fields) if model_fields else "KHÔNG có trường nào, hỏi TV1/TV6")
            leak = [x.get("student_id") for x in rows if x.get("face_embedding_512")]
            check("B5", "Pull KHÔNG trả vector 512", not leak, f"lộ ở: {leak[:5]}" if leak else "")
            bad192 = [x.get("student_id") for x in rows
                      if x.get("face_embedding") and len(x["face_embedding"]) != 192]
            check("B6", "Vector 192 trong pull đủ 192 số", not bad192, f"sai ở: {bad192[:5]}" if bad192 else "")
            with_photo = sum(1 for x in rows if x.get("photo_sha256") or x.get("photo_base64"))
            rec("B7", "Số sinh viên có ảnh trong pull", "INFO", f"{with_photo}/{len(rows)}")
        else:
            rec("B3", "Pull không có sinh viên nào", "INFO", "giảng viên chưa có sinh viên")

    # ---------- C. Đăng ký có ảnh ----------
    if not PHOTO or not os.path.isfile(PHOTO):
        for cid, name in (("C1", "Đăng ký có ảnh"), ("C2", "Chống trùng mặt"), ("C3", "Pull thấy sinh viên mới")):
            rec(cid, name, "SKIP", "chưa đặt TEST_PHOTO")
        finish()
        return

    sid1 = f"ZCHK{int(time.time())}"
    r1 = register(admin_tok, sid1)
    if r1.status_code == 409:
        rec("C1", "Đăng ký có ảnh", "SKIP",
            f"ảnh này đã thuộc sinh viên khác ({r1.json().get('error', {}).get('details')}), xóa mã đó hoặc đổi ảnh")
        finish()
        return
    if not check("C1", "POST /students có ảnh trả 201", r1.status_code == 201, f"{r1.status_code} {err_code(r1)}"):
        finish()
        return
    created.append(sid1)
    st = r1.json().get("student", {})
    model_fields = {k: st.get(k) for k in st if "model" in k.lower()}
    rec("C1a", "Trường model trong phản hồi đăng ký", "INFO" if model_fields else "FAIL",
        model_fields if model_fields else "không có trường model")
    check("C1b", "Có vector 192 (đủ 192 số)", len(st.get("face_embedding") or []) == 192,
          len(st.get("face_embedding") or []))
    rec("C1c", "Số chiều vector 512 server lưu", "INFO", len(st.get("face_embedding_512") or []))
    check("C1d", "Lưu checkin_password (lỗi cũ TV3)", st.get("checkin_password") == DUMMY_HASH,
          st.get("checkin_password"))
    check("C1e", "Có ảnh đã lưu (photo_path)", bool(st.get("photo_path")))
    rec("C1f", "Phản hồi đăng ký có lộ vector 512 cho client?", "INFO" if st.get("face_embedding_512") else "PASS",
        "có trả 512" if st.get("face_embedding_512") else "không trả")

    sid2 = sid1 + "B"
    r2 = register(admin_tok, sid2)
    if r2.status_code == 201:
        created.append(sid2)
    dup = (r2.json().get("error", {}) if r2.status_code == 409 else {})
    check("C2", "Đăng ký lại cùng mặt bị chặn 409 FACE_ALREADY_REGISTERED",
          r2.status_code == 409 and dup.get("code") == "FACE_ALREADY_REGISTERED"
          and (dup.get("details") or {}).get("student_id") == sid1,
          f"{r2.status_code} {err_code(r2)} {dup.get('details')}")

    seq = st.get("seq")
    if seq is not None:
        _, new_rows = pull_all(lect_tok, after_seq=max(int(seq) - 1, 0))
        check("C3", "Giảng viên pull thấy sinh viên mới", any(x.get("student_id") == sid1 for x in new_rows),
              f"môn {SUBJECT} phải của giảng viên này")
    else:
        rec("C3", "Pull thấy sinh viên mới", "SKIP", "phản hồi không có seq")

    # ---------- D. Điểm danh bằng ảnh (tùy chọn) ----------
    if RUN_ATT:
        with open(PHOTO, "rb") as fh:
            ra = requests.post(f"{BASE}/attendance/face", headers=hdr(admin_tok),
                               data={"student_id": sid1, "subject_id": SUBJECT},
                               files={"photo": (os.path.basename(PHOTO), fh, "image/jpeg")}, timeout=TIMEOUT)
        rec("D1", "POST /attendance/face đúng mặt", "INFO", f"{ra.status_code} {err_code(ra)} {ra.text[:200]}")
    else:
        rec("D1", "POST /attendance/face", "SKIP", "đặt RUN_ATTENDANCE=1 để chạy (ghi 1 dòng điểm danh)")

    finish()


def finish():
    for sid in created:
        try:
            rd = requests.delete(f"{BASE}/students/{sid}", headers=hdr(login(ADMIN)), timeout=TIMEOUT)
            rec("Z", f"Dọn {sid}", "INFO", rd.status_code)
        except Exception as exc:  # noqa: BLE001
            rec("Z", f"Dọn {sid}", "FAIL", exc)
    with open("ket_qua_mbf_contract.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Mã", "Nội dung", "Kết quả", "Ghi chú"])
        w.writerows(results)
    n = {k: sum(1 for x in results if x[2] == k) for k in ("PASS", "FAIL", "INFO", "SKIP")}
    print(f"\nTổng: {n['PASS']} PASS, {n['FAIL']} FAIL, {n['INFO']} INFO, {n['SKIP']} SKIP -> ket_qua_mbf_contract.csv")
    sys.exit(1 if n["FAIL"] else 0)


if __name__ == "__main__":
    main()
