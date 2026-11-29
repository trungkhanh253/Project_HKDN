package com.iritech.irissample;

import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.FaceRepository;

/** Both entry points use identical partial-import accounting and sanitized diagnostics. */
final class StudentImport {
    interface Permission { boolean allowed(); }
    static final class Result {
        int added, existing, failed;
        final java.util.List<String> errors = new java.util.ArrayList<>();
        String summary() {
            StringBuilder summary = new StringBuilder("Thêm mới: " + added + ", đã tồn tại: " + existing + ", dòng lỗi: " + failed);
            for (String error : errors) summary.append('\n').append(error);
            return summary.toString();
        }
    }
    static Result save(StudentCsvParser.Result parsed, FaceRepository repo, String subject, Permission permission) {
        Result result = new Result();
        result.failed = parsed.skipped;
        result.errors.addAll(parsed.errors);
        for (int i = 0; i < parsed.students.size(); i++) {
            StudentEntity student = parsed.students.get(i);
            int line = parsed.lineNumbers.get(i);
            if (!permission.allowed()) {
                result.failed++;
                result.errors.add("Dòng " + line + ": Không có quyền import");
                continue;
            }
            try {
                if (subject == null || subject.isEmpty()) {
                    if (repo.insertStudentWithoutFace(student)) result.added++; else result.existing++;
                } else if (repo.students().getById(student.studentId) != null) {
                    result.existing++;
                } else {
                    repo.saveStudentWithPassword(student, subject, false, false);
                    result.added++;
                }
            } catch (RuntimeException failed) {
                result.failed++;
                result.errors.add("Dòng " + line + ": Không thể lưu bản ghi");
            }
        }
        return result;
    }
}
