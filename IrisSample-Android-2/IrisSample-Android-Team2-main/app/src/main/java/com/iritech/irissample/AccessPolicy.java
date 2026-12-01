package com.iritech.irissample;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.widget.Toast;

/** Single source of truth for local application permissions. Unknown identities are denied. */
final class AccessPolicy {
    enum Action {
        PROFILE, ADMIN_MANAGE, SUBJECT_LIST, SUBJECT_VIEW, SUBJECT_CREATE, SUBJECT_EDIT,
        STUDENT_GLOBAL_VIEW, STUDENT_VIEW, STUDENT_EDIT, STUDENT_IMPORT,
        STUDENT_UNENROLL, STUDENT_DELETE_GLOBAL, ATTENDANCE, BACKUP, DEMO, EMAIL_SEND
    }
    enum Decision { DENY, OWN_ONLY, ALLOW }

    private static String signedInEmail;
    private static final long SESSION_TTL_MS = 12L * 60 * 60 * 1000;

    private AccessPolicy() { }

    static void signIn(String email) { signedInEmail = email; }
    static void signIn(String email, String role, String adminId) { signIn(email); }
    static void signOut() { signedInEmail = null; }
    static String email() { return signedInEmail; }

    static void saveSession(Context context) {
        if (signedInEmail == null) return;
        context.getSharedPreferences("login_session", Context.MODE_PRIVATE).edit()
                .putString("email", signedInEmail)
                .putLong("signed_in_at", System.currentTimeMillis()).apply();
    }

    static void restoreSession(Context context) {
        android.content.SharedPreferences prefs = context.getSharedPreferences(
                "login_session", Context.MODE_PRIVATE);
        String email = prefs.getString("email", null);
        long signedInAt = prefs.getLong("signed_in_at", 0);
        long age = System.currentTimeMillis() - signedInAt;
        if (email != null && signedInAt > 0 && age >= 0 && age < SESSION_TTL_MS) {
            signedInEmail = email;
        } else {
            signedInEmail = null;
            prefs.edit().clear().apply();
        }
    }

    static void clearSession(Context context) {
        signOut();
        context.getSharedPreferences("login_session", Context.MODE_PRIVATE).edit().clear().apply();
    }

    static Decision decide(String role, Action action, boolean owned) {
        if (action == null || !"SUPER_ADMIN".equals(role) && !"ADMIN".equals(role)) return Decision.DENY;
        if (action == Action.EMAIL_SEND) return "SUPER_ADMIN".equals(role)
                ? Decision.ALLOW : Decision.DENY;
        if ("SUPER_ADMIN".equals(role)) return Decision.ALLOW;
        switch (action) {
            case PROFILE:
            case SUBJECT_LIST:
            case SUBJECT_CREATE:
            case STUDENT_GLOBAL_VIEW:
            case DEMO:
                return Decision.ALLOW;
            case SUBJECT_VIEW:
            case SUBJECT_EDIT:
            case STUDENT_VIEW:
            case STUDENT_EDIT:
            case STUDENT_IMPORT:
            case STUDENT_UNENROLL:
            case ATTENDANCE:
                return Decision.OWN_ONLY;
            default:
                return Decision.DENY;
        }
    }

    static boolean can(DatabaseHelper db, Action action, String subjectId) {
        String email = signedInEmail;
        if (email == null || db == null) return false;
        Decision decision = decide(db.getAdminRole(email), action, false);
        if (decision == Decision.ALLOW) return true;
        if (decision != Decision.OWN_ONLY || subjectId == null || subjectId.isEmpty()) return false;
        String adminId = db.getAdminIdByEmail(email);
        return adminId != null && db.isSubjectOwnedByAdmin(subjectId, adminId);
    }

    static boolean canEditStudent(DatabaseHelper db, String subjectId, String studentId) {
        if (studentId == null || studentId.trim().isEmpty()
                || !can(db, Action.STUDENT_EDIT, subjectId)) return false;
        if ("SUPER_ADMIN".equals(db.getAdminRole(signedInEmail))) return true;
        try (Cursor student = db.getReadableDatabase().rawQuery(
                "SELECT 1 FROM students WHERE student_id = ?", new String[]{studentId})) {
            if (!student.moveToFirst()) return true;
        }
        try (Cursor enrolled = db.getReadableDatabase().rawQuery(
                "SELECT 1 FROM enrollments WHERE student_id = ? AND subject_id = ?",
                new String[]{studentId, subjectId})) {
            return enrolled.moveToFirst();
        }
    }

    static boolean require(Activity activity, DatabaseHelper db, Action action, String subjectId) {
        if (can(db, action, subjectId)) return true;
        Toast.makeText(activity, "Không có quyền truy cập", Toast.LENGTH_SHORT).show();
        activity.finish();
        return false;
    }

    static boolean matchesIntentEmail(Intent intent) {
        String supplied = intent.getStringExtra("USER_EMAIL");
        return signedInEmail != null && signedInEmail.equals(supplied);
    }
}
